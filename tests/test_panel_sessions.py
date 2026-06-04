"""/api/sessions — list sessions from claude_events.

Hits ClickHouse to aggregate `claude_code.user_prompt` event windows per
session. Filter-by-team uses the §4 two-paths rule: Claude Code surface uses
the event resource-attr `team` (translated by ch_query.build); Cowork surface
joins through the Postgres `users.team`.
"""

from __future__ import annotations

from cfo_web.ch_client import InMemoryChClient
from cfo_web.panels.sessions import sessions
from cfo_web.prom_client import InMemoryPromClient
from cfo_web.scope import AuthCtx
from cfo_web.users import InMemoryUserStore


def _store_two_users() -> InMemoryUserStore:
    s = InMemoryUserStore()
    s.insert(
        oidc_subject="sub-alice",
        email="alice@acme.com",
        email_normalized="alice@acme.com",
        account_uuid="acc_A",
        role="member",
    )
    s.insert(
        oidc_subject="sub-carol",
        email="carol@acme.com",
        email_normalized="carol@acme.com",
        enduser_id="carol@acme.com",
        role="member",
    )
    return s


def test_admin_lists_all_sessions():
    fake_rows = [
        {"session_id": "s1", "user_id": "u1", "started": "2026-05-15T10:00:00Z"},
        {"session_id": "s2", "user_id": "u2", "started": "2026-05-15T11:00:00Z"},
    ]
    ch = InMemoryChClient(seed=fake_rows)
    out = sessions(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        prom=InMemoryPromClient(),
        store=_store_two_users(),
        teams_by_account_uuid={},
        teams_by_enduser_id={},
    )
    assert len(out["items"]) == 2


def test_pagination_limit_offset():
    fake_rows = [
        {"session_id": f"s{i}", "user_id": "u1", "started": "2026-05-15T10:00:00Z"}
        for i in range(10)
    ]
    ch = InMemoryChClient(seed=fake_rows)
    out = sessions(
        ctx=AuthCtx(role="admin"),
        params={"limit": "3", "offset": "5"},
        ch=ch,
        prom=InMemoryPromClient(),
        store=_store_two_users(),
        teams_by_account_uuid={},
        teams_by_enduser_id={},
    )
    assert len(out["items"]) == 3
    assert out["items"][0]["session_id"] == "s5"
    assert out["limit"] == 3
    assert out["offset"] == 5


def test_member_scope_filters_to_own_via_query():
    ch = InMemoryChClient(seed=[])
    sessions(
        ctx=AuthCtx(role="member", account_uuid="acc_A"),
        params={},
        ch=ch,
        prom=InMemoryPromClient(),
        store=_store_two_users(),
        teams_by_account_uuid={},
        teams_by_enduser_id={},
    )
    # Member's SQL must have the scope predicate first.
    assert ch.queries, "should have executed at least one query"
    sql, params = ch.queries[0]
    where_pos = sql.upper().index("WHERE")
    rest = sql[where_pos:]
    first = rest.split(" AND ")[0]
    assert "account_uuid" in first
    assert params["scope_account_uuid_0"] == "acc_A"


def test_team_filter_resolves_to_account_uuid_scope():
    """PR #3 replaces the old §4 dual-path team semantics (resource-attr for
    Claude Code surface, Postgres-map post-filter for Cowork) with a single
    admin-managed users.team resolution at parse_query time. After this PR,
    `?team=platform` on either surface lands in spec.account_uuids via the
    user store, so the panel sees the team filter as a scope predicate on
    the join key — no more dual-path code path in the panel handler."""
    store = _store_two_users()
    # Tag alice with team=platform via the store. After this, parse_query's
    # team resolution should put acc_A into spec.account_uuids.
    alice = store.find_by_email_normalized("alice@acme.com")
    store.update_team(alice.id, "platform")

    ch = InMemoryChClient(seed=[])
    sessions(
        ctx=AuthCtx(role="admin"),
        params={"team": "platform", "source": "claude_code"},
        ch=ch,
        prom=InMemoryPromClient(),
        store=store,
        teams_by_account_uuid={},
        teams_by_enduser_id={},
    )
    assert ch.queries, "expected at least one query"
    sql, params = ch.queries[0]
    # The resource-attr clause must NOT appear — the team filter is purely
    # identity-based now.
    assert "resources['team']" not in sql
    # acc_A is in the scope predicate (first WHERE clause after WHERE).
    assert "account_uuid IN" in sql
    assert "acc_A" in params.values()


def test_events_count_uses_count_star_not_user_prompt_filter():
    """GH #28: the SQL must group across ALL events for the session and
    return total telemetry rows in `events`. The old code filtered to
    `event_name='claude_code.user_prompt'` before aggregating, so the
    `events` column silently undercounted (3 instead of 119 in repro)."""
    ch = InMemoryChClient(seed=[])
    sessions(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        prom=InMemoryPromClient(),
        store=_store_two_users(),
        teams_by_account_uuid={},
        teams_by_enduser_id={},
    )
    assert ch.queries, "expected the panel to emit a query"
    sql, params = ch.queries[0]
    # `count() AS events` must be a plain count over the filtered window,
    # not a count restricted to one event_name.
    assert "count() AS events" in sql
    # Prompts column lets the panel still show how many user prompts.
    assert "countIf(event_name = 'claude_code.user_prompt') AS prompts" in sql
    # event_name IN (...) must NOT be present — that's the bug pattern.
    assert "event_name IN" not in sql


def test_session_groups_by_session_id_only():
    """Codex review of GH #28 fix: bundling user_id / account_uuid /
    enduser_id into GROUP BY splits a single session into multiple rows
    whenever the identity attributes aren't stable across all the session's
    events (e.g. Claude Code starts anonymous, signs in mid-session, emits
    later events with account_uuid set). Group at session_id granularity
    and pick a representative identity via `any()` / `anyIf(... != '')`."""
    ch = InMemoryChClient(seed=[])
    sessions(
        ctx=AuthCtx(role="admin"),
        params={},
        ch=ch,
        prom=InMemoryPromClient(),
        store=_store_two_users(),
        teams_by_account_uuid={},
        teams_by_enduser_id={},
    )
    sql, _ = ch.queries[0]
    # Grouping at session_id only.
    assert "GROUP BY session_id\n" in sql + "\n" or "GROUP BY session_id " in sql + " "
    # Identity columns come through anyIf so a partially-identified
    # session collapses to one row with the non-empty value picked.
    assert "anyIf(account_uuid, account_uuid != '') AS account_uuid" in sql
    assert "anyIf(enduser_id, enduser_id != '') AS enduser_id" in sql
    # user_id can use any() — it's stable per session in practice.
    assert "any(user_id) AS user_id" in sql


def test_team_filter_with_no_members_denies_all():
    """An admin can ask for a team that isn't populated. parse_query sets
    spec.deny_all so the panel returns zero rows rather than silently
    falling back to the full-fleet view (which would surprise the operator
    who typed `team=` specifically to scope down)."""
    ch = InMemoryChClient(
        seed=[
            {
                "session_id": "s_x",
                "user_id": "u1",
                "account_uuid": "acc_A",
                "enduser_id": "",
                "started": "2026-05-15T10:00:00Z",
            },
        ]
    )
    out = sessions(
        ctx=AuthCtx(role="admin"),
        params={"team": "unknown-team"},
        ch=ch,
        prom=InMemoryPromClient(),
        store=_store_two_users(),
        teams_by_account_uuid={},
        teams_by_enduser_id={},
    )
    assert out["items"] == []
