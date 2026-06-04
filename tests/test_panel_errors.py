"""/api/errors — drill-down for api_error events."""

from __future__ import annotations

from cfo_web.ch_client import InMemoryChClient
from cfo_web.panels.errors import errors
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _store():
    s = InMemoryUserStore()
    s.insert(account_uuid="acc_M", email="m@x", role="admin")
    return s


def test_returns_recent_items_with_full_attrs():
    seed_items = [
        {
            "ts": "2026-06-02 12:00:00",
            "session_id": "sess-1",
            "account_uuid": "acc_A",
            "enduser_id": "",
            "model": "claude-opus-4-7",
            "error_type": "rate_limit",
            "message": "Too many requests",
            "status_code": "429",
        },
    ]

    # Route by SQL fingerprint AND assert the event_names filter so a
    # regression that drops `event_names=["api_error"]` from one of the
    # four queries fails the test instead of silently falling through to
    # the seed.
    def _has_api_error(params: dict) -> bool:
        return any("claude_code.api_error" == v for v in (params or {}).values())

    ch = InMemoryChClient(
        responses=[
            (
                lambda sql, p: "ORDER BY ts DESC" in sql and _has_api_error(p),
                seed_items,
            ),
            (
                lambda sql, p: "SELECT COUNT(*)" in sql and _has_api_error(p),
                [{"n": 7}],
            ),
            (
                lambda sql, p: (
                    "attributes['error']" in sql
                    and "GROUP BY" in sql
                    and _has_api_error(p)
                ),
                [{"k": "rate_limit", "n": 5}, {"k": "timeout", "n": 2}],
            ),
            (
                lambda sql, p: (
                    "attributes['model']" in sql
                    and "GROUP BY" in sql
                    and _has_api_error(p)
                ),
                [{"k": "claude-opus-4-7", "n": 7}],
            ),
        ]
    )
    out = errors(
        ctx=AuthCtx(role="admin"),
        params={"limit": "50"},
        ch=ch,
        store=_store(),
    )
    assert out["total"] == 7
    assert len(out["items"]) == 1
    item = out["items"][0]
    assert item["model"] == "claude-opus-4-7"
    assert item["error_type"] == "rate_limit"
    assert item["status_code"] == "429"
    assert item["user"] == "acc_A"
    assert {b["error_type"] for b in out["by_type"]} == {"rate_limit", "timeout"}
    assert {b["model"] for b in out["by_model"]} == {"claude-opus-4-7"}


def test_limit_param_clamped():
    ch = InMemoryChClient(seed=[])
    out = errors(
        ctx=AuthCtx(role="admin"),
        params={"limit": "9999"},  # > 200 → clamp to 200
        ch=ch,
        store=_store(),
    )
    assert out["total"] == 0
    list_sql, _ = ch.queries[0]
    assert "LIMIT 200" in list_sql


def test_limit_non_numeric_falls_back_to_default():
    """Codex finding: int(params['limit']) on a non-numeric value used to
    500. Should fall back to the default (50) instead."""
    ch = InMemoryChClient(seed=[])
    out = errors(
        ctx=AuthCtx(role="admin"),
        params={"limit": "abc"},
        ch=ch,
        store=_store(),
    )
    assert out["total"] == 0
    list_sql, _ = ch.queries[0]
    assert "LIMIT 50" in list_sql


def test_deny_all_empty():
    ch = InMemoryChClient(seed=[])
    out = errors(
        ctx=AuthCtx(role="member", account_uuid=""),
        params={},
        ch=ch,
        store=_store(),
    )
    assert out == {"items": [], "total": 0, "by_type": [], "by_model": []}
