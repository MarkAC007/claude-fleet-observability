"""/api/tools/latency + /api/tools/edit-acceptance — ClickHouse aggregates."""

from __future__ import annotations

from cfo_web.ch_client import InMemoryChClient
from cfo_web.panels.tools import edit_acceptance, latency
from cfo_web.prom_client import InMemoryPromClient
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _store():
    s = InMemoryUserStore()
    s.insert(account_uuid="acc_M", email="m@x", role="member")
    return s


# ---------------------------------------------------------------- latency


def test_latency_aggregates_per_tool():
    rows = [
        {"tool_name": "Bash", "duration_ms": 100},
        {"tool_name": "Bash", "duration_ms": 200},
        {"tool_name": "Bash", "duration_ms": 300},
        {"tool_name": "Bash", "duration_ms": 400},
        {"tool_name": "Bash", "duration_ms": 500},
        {"tool_name": "Read", "duration_ms": 50},
    ]
    ch = InMemoryChClient(seed=rows)
    out = latency(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        prom=InMemoryPromClient(),
        store=_store(),
    )
    by_tool = {t["tool_name"]: t for t in out["tools"]}
    assert by_tool["Bash"]["calls"] == 5
    assert by_tool["Bash"]["p50_ms"] == 300
    assert by_tool["Bash"]["p95_ms"] >= 480  # 95th of 100..500
    assert by_tool["Bash"]["max_ms"] == 500
    assert by_tool["Read"]["calls"] == 1


def test_latency_sql_reads_underscore_tool_name_attribute():
    """Regression for issue #26: query read `attributes['tool.name']` but
    Claude Code emits the attribute as `tool_name` (underscore). The dot-form
    matched zero rows so every tool_name column came back empty even though
    1012+ tool_result events were available."""
    ch = InMemoryChClient(seed=[])
    latency(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        prom=InMemoryPromClient(),
        store=_store(),
    )
    sql, _ = ch.queries[0]
    assert "attributes['tool_name']" in sql, (
        "latency SQL must select attributes['tool_name'] (underscore), "
        "not attributes['tool.name'] — see GH issue #26"
    )
    assert (
        "attributes['tool.name']" not in sql
    ), "latency SQL must NOT select attributes['tool.name'] (dot form)"


def test_edit_acceptance_sql_reads_underscore_tool_name_attribute():
    """Same as test_latency_sql_reads_underscore_tool_name_attribute, for the
    /api/tools/edit-acceptance path."""
    ch = InMemoryChClient(seed=[])
    edit_acceptance(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        prom=InMemoryPromClient(),
        store=_store(),
    )
    sql, _ = ch.queries[0]
    assert "attributes['tool_name']" in sql
    assert "attributes['tool.name']" not in sql


def test_latency_member_scope_in_sql():
    ch = InMemoryChClient(seed=[])
    latency(
        ctx=AuthCtx(role="member", account_uuid="acc_M"),
        params={},
        ch=ch,
        prom=InMemoryPromClient(),
        store=_store(),
    )
    sql, params = ch.queries[0]
    where_pos = sql.upper().index("WHERE")
    rest = sql[where_pos:]
    first = rest.split(" AND ")[0]
    assert "account_uuid" in first


# --------------------------------------------------- edit-acceptance


def test_edit_acceptance_ratios():
    rows = [
        {"tool_name": "Edit", "decision": "accept"},
        {"tool_name": "Edit", "decision": "accept"},
        {"tool_name": "Edit", "decision": "reject"},
        {"tool_name": "Write", "decision": "accept"},
    ]
    ch = InMemoryChClient(seed=rows)
    out = edit_acceptance(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        prom=InMemoryPromClient(),
        store=_store(),
    )
    by_tool = {t["tool_name"]: t for t in out["tools"]}
    assert by_tool["Edit"]["accept"] == 2
    assert by_tool["Edit"]["reject"] == 1
    assert by_tool["Edit"]["accept_rate"] == round(2 / 3, 4)
    assert by_tool["Write"]["accept_rate"] == 1.0


def test_edit_acceptance_event_name_filters_to_tool_decision():
    ch = InMemoryChClient(seed=[])
    edit_acceptance(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        prom=InMemoryPromClient(),
        store=_store(),
    )
    sql, params = ch.queries[0]
    # The event_name param must include the prefixed claude_code.tool_decision.
    assert "claude_code.tool_decision" in params.values()
