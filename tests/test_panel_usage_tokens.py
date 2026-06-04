"""/api/usage/tokens — Prometheus PromQL on claude_code_token_usage_tokens_total."""

from __future__ import annotations

from cfo_web.ch_client import InMemoryChClient
from cfo_web.panels.usage_tokens import usage_tokens
from cfo_web.prom_client import InMemoryPromClient
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _store():
    s = InMemoryUserStore()
    s.insert(account_uuid="acc_A", email="a@x", role="member")
    return s


def test_admin_returns_daily_series():
    series = [
        {
            "metric": {"model": "claude-opus-4-7"},
            "values": [
                ["1717200000", "100"],
                ["1717286400", "150"],
            ],
        },
    ]
    prom = InMemoryPromClient(responses=[("token_usage", series)])
    out = usage_tokens(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=InMemoryChClient(),
        prom=prom,
        store=_store(),
    )
    assert out["totals"]["total_tokens"] == 250
    assert len(out["daily"]) >= 1


def test_member_promql_label_selector_scopes_to_self():
    prom = InMemoryPromClient(responses=[("token_usage", [])])
    usage_tokens(
        ctx=AuthCtx(role="member", account_uuid="acc_SELF"),
        params={},
        ch=InMemoryChClient(),
        prom=prom,
        store=_store(),
    )
    assert prom.queries
    promql, _, _, _ = prom.queries[0]
    # First label inside {} must be the scope key.
    lbrace = promql.index("{")
    rbrace = promql.index("}")
    label_text = promql[lbrace + 1 : rbrace]
    first_label = label_text.split(",")[0].strip()
    assert 'user_account_uuid="acc_SELF"' == first_label or first_label.startswith(
        'user_account_uuid="acc_SELF"'
    )


def test_deny_all_returns_zero_total():
    prom = InMemoryPromClient(
        responses=[("token_usage", [{"metric": {}, "values": [["0", "999"]]}])]
    )
    out = usage_tokens(
        ctx=AuthCtx(role="member"),  # no account / enduser
        params={},
        ch=InMemoryChClient(),
        prom=prom,
        store=_store(),
    )
    assert out["totals"]["total_tokens"] == 0
