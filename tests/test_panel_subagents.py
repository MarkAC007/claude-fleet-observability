"""/api/subagents/activity tests."""

from __future__ import annotations

from cfo_web.ch_client import InMemoryChClient
from cfo_web.panels.subagents import subagents
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _store():
    s = InMemoryUserStore()
    s.insert(account_uuid="acc_M", email="m@x", role="admin")
    return s


def test_aggregates_runs_tokens_duration():
    rows = [
        {
            "agent_type": "general-purpose",
            "source": "built-in",
            "model": "claude-opus-4-7",
            "runs": 5,
            "sessions": 2,
            "users": 1,
            "total_tokens": 125000,
            "total_tool_uses": 30,
            "avg_duration_ms": 52000,
            "p95_duration_ms": 63000,
        },
        {
            "agent_type": "code-simplifier",
            "source": "built-in",
            "model": "claude-sonnet-4-6",
            "runs": 2,
            "sessions": 2,
            "users": 1,
            "total_tokens": 22000,
            "total_tool_uses": 8,
            "avg_duration_ms": 12000,
            "p95_duration_ms": 16000,
        },
    ]
    ch = InMemoryChClient(
        responses=[
            (lambda sql, _p: "GROUP BY agent_type" in sql, rows),
            (lambda sql, _p: "GROUP BY" not in sql, [{"runs": 7, "tokens": 147000}]),
        ]
    )
    out = subagents(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    assert out["total_runs"] == 7
    assert out["total_tokens"] == 147000
    top = out["items"][0]
    assert top["agent_type"] == "general-purpose"
    assert top["avg_duration_ms"] == 52000
    assert top["total_tool_uses"] == 30


def test_deny_all_returns_empty():
    ch = InMemoryChClient(seed=[{"agent_type": "x"}])
    out = subagents(
        ctx=AuthCtx(role="member"),
        params={},
        ch=ch,
        store=_store(),
    )
    assert out == {"items": [], "total_runs": 0, "total_tokens": 0}


def test_empty_agent_type_filtered_out():
    ch = InMemoryChClient(seed=[])
    subagents(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    sql, _ = ch.queries[0]
    assert "agent_type != ''" in sql
