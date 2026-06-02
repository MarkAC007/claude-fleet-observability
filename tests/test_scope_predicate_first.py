"""Anti: every panel emits queries with the scope predicate first.

For a non-admin context with `account_uuid` set, every ClickHouse SQL emitted
by a panel must have `account_uuid` as the first WHERE-list clause, and every
PromQL must have `user_account_uuid="..."` as the first label.

Mechanism: drive each panel with a fixed member ctx + an InMemory{Ch,Prom}Client
that captures the emitted query. Then assert the order property.
"""

from __future__ import annotations

import pytest

from cfo_web.ch_client import InMemoryChClient
from cfo_web.prom_client import InMemoryPromClient
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _store():
    s = InMemoryUserStore()
    s.insert(account_uuid="acc_M", role="member")
    return s


def _ctx():
    return AuthCtx(role="member", account_uuid="acc_M")


def _run_panel(name: str):
    from cfo_web.panels import (
        hooks as _hooks,
        productivity as _prod,
        sessions as _sess,
        summary as _summary,
        tools as _tools,
        usage_tokens as _ut,
    )

    ch = InMemoryChClient()
    prom = InMemoryPromClient()
    store = _store()
    ctx = _ctx()

    if name == "summary":
        _summary.summary(ctx, {}, ch=ch, prom=prom, store=store)
    elif name == "sessions":
        _sess.sessions(
            ctx,
            {},
            ch=ch,
            prom=prom,
            store=store,
            teams_by_account_uuid={},
            teams_by_enduser_id={},
        )
    elif name == "usage_tokens":
        _ut.usage_tokens(ctx, {}, ch=ch, prom=prom, store=store)
    elif name == "tools_latency":
        _tools.latency(ctx, {}, ch=ch, prom=prom, store=store)
    elif name == "tools_edit_acceptance":
        _tools.edit_acceptance(ctx, {}, ch=ch, prom=prom, store=store)
    elif name == "hooks_activity":
        _hooks.hooks_activity(ctx, {}, ch=ch, prom=prom, store=store)
    elif name == "productivity":
        _prod.productivity(ctx, {}, ch=ch, prom=prom, store=store)
    else:
        raise AssertionError(f"unknown panel {name!r}")
    return ch, prom


PANELS = [
    "summary",
    "sessions",
    "usage_tokens",
    "tools_latency",
    "tools_edit_acceptance",
    "hooks_activity",
    "productivity",
]


@pytest.mark.parametrize("panel", PANELS)
def test_clickhouse_queries_scope_first(panel):
    ch, _ = _run_panel(panel)
    for sql, params in ch.queries:
        # All emitted SQL must have WHERE and start the WHERE list with the
        # scope predicate.
        assert "WHERE" in sql.upper(), f"{panel}: SQL has no WHERE: {sql}"
        where_pos = sql.upper().index("WHERE")
        rest = sql[where_pos + len("WHERE") :].lstrip()
        first_clause = rest.split(" AND ")[0]
        assert "account_uuid" in first_clause, (
            f"{panel}: scope predicate not first; first clause was: {first_clause!r}"
        )
        assert "scope_account_uuid_0" in params, (
            f"{panel}: missing scope_account_uuid_0 bind in params: {params}"
        )


@pytest.mark.parametrize("panel", PANELS)
def test_promql_scope_first(panel):
    _, prom = _run_panel(panel)
    for promql, *_ in prom.queries:
        if "{" not in promql:
            # Unlabeled query — only valid for admin, which this test does not
            # exercise. Member always emits a label selector.
            raise AssertionError(f"{panel}: PromQL has no label selector: {promql}")
        lbrace = promql.index("{")
        rbrace = promql.index("}")
        first_label = promql[lbrace + 1 : rbrace].split(",")[0].strip()
        assert first_label.startswith('user_account_uuid="acc_M"'), (
            f"{panel}: scope label not first; first label was: {first_label!r}"
        )
