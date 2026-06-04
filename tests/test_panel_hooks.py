"""/api/hooks/activity — start/complete pair aggregation."""

from __future__ import annotations

from cfo_web.ch_client import InMemoryChClient
from cfo_web.panels.hooks import hooks_activity
from cfo_web.prom_client import InMemoryPromClient
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _store():
    s = InMemoryUserStore()
    s.insert(account_uuid="acc_M", email="m@x", role="member")
    return s


def test_admin_pairs_start_complete():
    rows = [
        {
            "event_name": "claude_code.hook_execution_start",
            "session_id": "s1",
            "ts": "2026-05-15T10:00:00Z",
        },
        {
            "event_name": "claude_code.hook_execution_complete",
            "session_id": "s1",
            "ts": "2026-05-15T10:00:00.500Z",
        },
        {
            "event_name": "claude_code.hook_execution_start",
            "session_id": "s1",
            "ts": "2026-05-15T10:01:00Z",
        },
        {
            "event_name": "claude_code.hook_execution_complete",
            "session_id": "s1",
            "ts": "2026-05-15T10:01:00.200Z",
        },
        # Unpaired start — should still increment fires but not pairs.
        {
            "event_name": "claude_code.hook_execution_start",
            "session_id": "s2",
            "ts": "2026-05-15T10:02:00Z",
        },
    ]
    ch = InMemoryChClient(seed=rows)
    out = hooks_activity(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        prom=InMemoryPromClient(),
        store=_store(),
    )
    assert out["fires"] == 3
    assert out["pairs"] == 2
    assert out["p95_ms_paired"] > 0


def test_member_query_scopes_first():
    ch = InMemoryChClient(seed=[])
    hooks_activity(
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
