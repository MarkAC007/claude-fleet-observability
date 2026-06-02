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
    # Route by SQL fingerprint so each of the four ch.execute() calls in
    # errors() gets its own canned response.
    ch = InMemoryChClient(
        responses=[
            (lambda sql, _p: "ORDER BY ts DESC" in sql, seed_items),
            (lambda sql, _p: "SELECT COUNT(*)" in sql, [{"n": 7}]),
            (
                lambda sql, _p: "attributes['error']" in sql and "GROUP BY" in sql,
                [{"k": "rate_limit", "n": 5}, {"k": "timeout", "n": 2}],
            ),
            (
                lambda sql, _p: "attributes['model']" in sql and "GROUP BY" in sql,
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


def test_deny_all_empty():
    ch = InMemoryChClient(seed=[])
    out = errors(
        ctx=AuthCtx(role="member", account_uuid=""),
        params={},
        ch=ch,
        store=_store(),
    )
    assert out == {"items": [], "total": 0, "by_type": [], "by_model": []}
