"""/api/models/usage tests."""

from __future__ import annotations

from cfo_web.ch_client import InMemoryChClient
from cfo_web.panels.models import models
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _store():
    s = InMemoryUserStore()
    s.insert(account_uuid="acc_M", email="m@x", role="admin")
    return s


def test_aggregates_per_model():
    items_rows = [
        {
            "model": "claude-opus-4-7",
            "requests": 800,
            "sessions": 12,
            "users": 1,
            "cost_usd": 22.5,
            "input_tokens": 50000,
            "output_tokens": 60000,
            "cache_read_tokens": 1500000,
            "cache_creation_tokens": 25000,
            "avg_duration_ms": 1400,
            "p95_duration_ms": 8000,
        },
        {
            "model": "claude-sonnet-4-6",
            "requests": 200,
            "sessions": 3,
            "users": 1,
            "cost_usd": 0.8,
            "input_tokens": 10000,
            "output_tokens": 8000,
            "cache_read_tokens": 50000,
            "cache_creation_tokens": 2000,
            "avg_duration_ms": 600,
            "p95_duration_ms": 2200,
        },
    ]
    # Route the two queries by SQL fingerprint: the items query uses
    # GROUP BY model, the totals query has no GROUP BY.
    ch = InMemoryChClient(
        responses=[
            (lambda sql, _p: "GROUP BY model" in sql, items_rows),
            (lambda sql, _p: "GROUP BY model" not in sql, [{"cost_usd": 23.3, "tokens": 1705000}]),
        ]
    )
    out = models(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    assert out["total_cost_usd"] == 23.3
    assert out["total_tokens"] == 1705000
    top = out["items"][0]
    assert top["model"] == "claude-opus-4-7"
    assert top["cost_usd"] == 22.5
    assert top["cache_read_tokens"] == 1500000


def test_deny_all_returns_empty():
    ch = InMemoryChClient(seed=[{"model": "x"}])
    out = models(
        ctx=AuthCtx(role="member"),
        params={},
        ch=ch,
        store=_store(),
    )
    assert out == {"items": [], "total_cost_usd": 0.0, "total_tokens": 0}


def test_empty_model_filtered_out():
    ch = InMemoryChClient(seed=[])
    models(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    sql, _ = ch.queries[0]
    assert "model != ''" in sql
