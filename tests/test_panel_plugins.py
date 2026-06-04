"""/api/plugins/deployed — fleet plugin inventory."""

from __future__ import annotations

from cfo_web.ch_client import InMemoryChClient
from cfo_web.panels.plugins import plugins
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _store():
    s = InMemoryUserStore()
    s.insert(account_uuid="acc_M", email="m@x", role="admin")
    return s


def test_aggregates_loads_users_sessions():
    rows = [
        {
            "plugin": "superpowers",
            "version": "5.1.0",
            "marketplace": "claude-plugins-official",
            "scope": "official",
            "has_hooks": "true",
            "has_mcp": "false",
            "skill_path_count": 1,
            "loads": 18,
            "users": 4,
            "sessions": 9,
        },
        {
            "plugin": "frontend-design",
            "version": "2.0.0",
            "marketplace": "claude-plugins-official",
            "scope": "official",
            "has_hooks": "false",
            "has_mcp": "false",
            "skill_path_count": 1,
            "loads": 6,
            "users": 2,
            "sessions": 5,
        },
        {
            "plugin": "superpowers",
            "version": "4.9.0",  # older version still in the field
            "marketplace": "claude-plugins-official",
            "scope": "official",
            "has_hooks": "true",
            "has_mcp": "false",
            "skill_path_count": 1,
            "loads": 2,
            "users": 1,
            "sessions": 2,
        },
    ]
    ch = InMemoryChClient(
        responses=[
            (lambda sql, _p: "GROUP BY plugin" in sql, rows),
            (lambda sql, _p: "GROUP BY" not in sql, [{"plugins": 2, "pairs": 3}]),
        ]
    )
    out = plugins(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    assert out["total_plugins"] == 2  # superpowers + frontend-design
    assert out["total_pairs"] == 3  # 2 versions of superpowers + 1 of frontend-design
    top = out["items"][0]
    assert top["plugin"] == "superpowers"
    assert top["version"] == "5.1.0"
    assert top["loads"] == 18
    assert top["has_hooks"] is True
    assert top["has_mcp"] is False
    assert top["users"] == 4


def test_string_booleans_normalize():
    """OTLP ships booleans as strings — has_hooks='true' must surface
    as Python True so the SPA doesn't have to special-case it."""
    rows = [
        {
            "plugin": "x",
            "version": "1",
            "marketplace": "m",
            "scope": "official",
            "has_hooks": "True",
            "has_mcp": "FALSE",
            "skill_path_count": "3",
            "loads": 1,
            "users": 1,
            "sessions": 1,
        }
    ]
    ch = InMemoryChClient(seed=rows)
    out = plugins(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    item = out["items"][0]
    assert item["has_hooks"] is True
    assert item["has_mcp"] is False
    assert item["skill_path_count"] == 3


def test_deny_all_returns_empty():
    ch = InMemoryChClient(seed=[{"plugin": "noop"}])
    out = plugins(
        ctx=AuthCtx(role="member"),  # no join key → deny_all
        params={},
        ch=ch,
        store=_store(),
    )
    assert out == {"items": [], "total_plugins": 0}


def test_member_scope_emits_account_uuid_filter():
    ch = InMemoryChClient(seed=[])
    plugins(
        ctx=AuthCtx(role="member", account_uuid="acc_M"),
        params={},
        ch=ch,
        store=_store(),
    )
    sql, params = ch.queries[0]
    assert "account_uuid IN" in sql
    assert any("scope_account_uuid" in k for k in params.keys())


def test_empty_plugin_names_filtered_out():
    ch = InMemoryChClient(seed=[])
    plugins(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        store=_store(),
    )
    sql, _ = ch.queries[0]
    assert "plugin_name != ''" in sql
