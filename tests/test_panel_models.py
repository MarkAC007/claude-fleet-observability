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
            (
                lambda sql, _p: "GROUP BY model" not in sql,
                [{"cost_usd": 23.3, "tokens": 1705000}],
            ),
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
    assert out == {
        "items": [],
        "total_cost_usd": 0.0,
        "total_tokens": 0,
        "blended_cost_per_mtok": 0.0,
    }


def test_known_model_carries_list_rates():
    """Rows for Anthropic models (in the pricing table) must include the
    per-class $/Mtok rates. Operators rely on these to answer 'Opus is N×
    Sonnet on output'."""
    items_rows = [
        {
            "model": "claude-opus-4-7",
            "requests": 1,
            "sessions": 1,
            "users": 1,
            "cost_usd": 1.0,
            "input_tokens": 100,
            "output_tokens": 200,
            "cache_read_tokens": 1000,
            "cache_creation_tokens": 50,
            "avg_duration_ms": 0,
            "p95_duration_ms": 0,
        }
    ]
    ch = InMemoryChClient(
        responses=[
            (lambda sql, _p: "GROUP BY model" in sql, items_rows),
            (
                lambda sql, _p: "GROUP BY model" not in sql,
                [{"cost_usd": 1.0, "tokens": 1350}],
            ),
        ]
    )
    out = models(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    row = out["items"][0]
    # Opus 4.7 post-2026 list rates: $5 in / $25 out / $0.50 cache_read /
    # $6.25 cache_creation per Mtok. Validated against live cost_usd on
    # 2026-06-04 (see pricing.py docstring).
    assert row["rate_input_per_mtok"] == 5.0
    assert row["rate_output_per_mtok"] == 25.0
    assert row["rate_cache_read_per_mtok"] == 0.50
    assert row["rate_cache_creation_per_mtok"] == 6.25
    # 1.0 USD / 1350 tokens * 1e6 = 740.74... per Mtok
    assert row["observed_blended_per_mtok"] > 0


def test_unknown_model_returns_null_rates():
    """Unknown models must surface None per-class rates so the UI can render
    "—" rather than fabricate a rate."""
    items_rows = [
        {
            "model": "claude-banana-9-9",
            "requests": 1,
            "sessions": 1,
            "users": 1,
            "cost_usd": 0.0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "cache_creation_tokens": 0,
            "avg_duration_ms": 0,
            "p95_duration_ms": 0,
        }
    ]
    ch = InMemoryChClient(
        responses=[
            (lambda sql, _p: "GROUP BY model" in sql, items_rows),
            (
                lambda sql, _p: "GROUP BY model" not in sql,
                [{"cost_usd": 0.0, "tokens": 0}],
            ),
        ]
    )
    out = models(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    row = out["items"][0]
    assert row["rate_input_per_mtok"] is None
    assert row["rate_output_per_mtok"] is None
    assert row["rate_cache_read_per_mtok"] is None
    assert row["rate_cache_creation_per_mtok"] is None


def test_blended_fleet_rate_in_panel_header():
    """Top-level blended_cost_per_mtok = total_cost / total_tokens * 1e6,
    the single rate the panel header surfaces."""
    items_rows = [
        {
            "model": "claude-opus-4-7",
            "requests": 1,
            "sessions": 1,
            "users": 1,
            "cost_usd": 10.0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "cache_creation_tokens": 0,
            "avg_duration_ms": 0,
            "p95_duration_ms": 0,
        }
    ]
    ch = InMemoryChClient(
        responses=[
            (lambda sql, _p: "GROUP BY model" in sql, items_rows),
            (
                lambda sql, _p: "GROUP BY model" not in sql,
                [{"cost_usd": 10.0, "tokens": 2_000_000}],
            ),
        ]
    )
    out = models(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    # $10 / 2M tokens * 1e6 = $5.00 / Mtok blended.
    assert out["blended_cost_per_mtok"] == 5.0


def test_blended_fleet_rate_zero_when_no_tokens():
    """No divide-by-zero when the filtered window has no requests."""
    ch = InMemoryChClient(
        responses=[
            (lambda sql, _p: "GROUP BY model" in sql, []),
            (
                lambda sql, _p: "GROUP BY model" not in sql,
                [{"cost_usd": 0.0, "tokens": 0}],
            ),
        ]
    )
    out = models(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    assert out["blended_cost_per_mtok"] == 0.0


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
