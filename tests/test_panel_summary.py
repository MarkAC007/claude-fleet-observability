"""/api/summary panel — KPI quintet (sessions / tokens / tools / errors / cost).

All five fields now come from ClickHouse. Prom counters were undercounting
by ~85× on live data because they only capture the latest scraped batch.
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


def _ch_with(
    *,
    sess_count: int = 0,
    tool_count: int = 0,
    error_count: int = 0,
    tokens: int = 0,
    cost_usd: float = 0.0,
) -> InMemoryChClient:
    """Route the four ClickHouse queries the panel issues by predicate."""
    return InMemoryChClient(
        responses=[
            (
                lambda sql, p: (
                    "claude_code.api_request" in (p or {}).values()
                    and "input_tokens" in sql
                ),
                [{"tokens": tokens, "cost_usd": cost_usd}],
            ),
            (
                lambda sql, p: (
                    "claude_code.user_prompt" in (p or {}).values()
                    and "DISTINCT" in sql
                ),
                [{"n": sess_count}],
            ),
            (
                lambda sql, p: (
                    "claude_code.tool_result" in (p or {}).values()
                    and "DISTINCT" not in sql
                    and "input_tokens" not in sql
                ),
                [{"n": tool_count}],
            ),
            (
                lambda sql, p: "claude_code.api_error" in (p or {}).values(),
                [{"n": error_count}],
            ),
        ]
    )


def test_admin_summary_returns_fleet_totals():
    out = summary(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=_ch_with(
            sess_count=17,
            tool_count=42,
            error_count=3,
            tokens=12345,
            cost_usd=1.25,
        ),
        prom=InMemoryPromClient(seed=[]),  # unused on the new code path
        store=_store(),
    )
    assert out["sessions"] == 17
    assert out["tokens"] == 12345
    assert out["tools"] == 42
    assert out["errors"] == 3
    assert out["cost_usd"] == 1.25


def test_member_summary_returns_own_totals():
    out = summary(
        ctx=AuthCtx(role="member", account_uuid="acc_A"),
        params={},
        ch=_ch_with(
            sess_count=2,
            tool_count=5,
            error_count=1,
            tokens=200,
            cost_usd=0.05,
        ),
        prom=InMemoryPromClient(seed=[]),
        store=_store(),
    )
    assert out["sessions"] == 2
    assert out["tokens"] == 200
    assert out["tools"] == 5
    assert out["errors"] == 1
    assert out["cost_usd"] == 0.05


def test_unlinked_member_summary_returns_zeros():
    out = summary(
        ctx=AuthCtx(role="member"),
        params={},
        ch=InMemoryChClient(seed=[{"n": 999}]),
        prom=InMemoryPromClient(seed=[]),
        store=_store(),
    )
    assert out == {
        "sessions": 0,
        "tokens": 0,
        "tools": 0,
        "errors": 0,
        "cost_usd": 0.0,
        "scope": "denied",
    }


def test_summary_scope_predicate_first_for_member():
    """Every CH SQL emitted for a non-admin scopes on account_uuid as its
    first WHERE clause."""
    ch = _ch_with(
        sess_count=0,
        tool_count=0,
        error_count=0,
        tokens=0,
        cost_usd=0.0,
    )
    summary(
        ctx=AuthCtx(role="member", account_uuid="acc_A"),
        params={},
        ch=ch,
        prom=InMemoryPromClient(seed=[]),
        store=_store(),
    )
    for sql, params in ch.queries:
        where_pos = sql.upper().index("WHERE")
        rest = sql[where_pos:]
        first_predicate = rest.split(" AND ")[0]
        assert "account_uuid" in first_predicate, (
            f"non-admin SQL must scope first: {sql}"
        )
        assert params["scope_account_uuid_0"] == "acc_A"


def test_summary_does_not_query_prometheus():
    """Regression for the 85× undercount bug: the summary panel must NOT
    fall back to Prometheus for tokens or cost. Operators who saw the KPI
    cost disagree with the Models panel cost by orders of magnitude got
    burned when Prom was the source."""
    # If summary calls prom.query_range, it lands in this list.
    prom_calls: list[str] = []

    class _RecordingProm(InMemoryPromClient):
        def query_range(self, promql, **kw):
            prom_calls.append(promql)
            return []

    summary(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=_ch_with(),
        prom=_RecordingProm(seed=[]),
        store=_store(),
    )
    assert prom_calls == [], (
        f"summary must read tokens+cost from ClickHouse, not Prometheus; "
        f"got these Prom queries instead: {prom_calls}"
    )
