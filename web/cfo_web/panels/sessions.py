"""/api/sessions — paginated session list.

Reads `claude_events` aggregated by `session.id` from ClickHouse. Filter-by-team
follows the DESIGN §4 two-paths rule:

  - Claude Code surface: team is an event resource-attr. ch_query.build()
    emits a `resources['team'] = %(team)s` predicate.
  - Cowork surface: team is on `users.team` (Postgres). We resolve each row's
    user → team via the `teams_by_account_uuid` / `teams_by_enduser_id` maps
    (hydrated at request time by app.py) and post-filter.
"""

from __future__ import annotations

from cfo_web.ch_client import ChClient
from cfo_web.ch_query import build as ch_build
from cfo_web.filters import parse_query
from cfo_web.prom_client import PromClient
from cfo_web.scope import AuthCtx, scope_to_filter
from cfo_web.users import UserStore


def sessions(
    ctx: AuthCtx,
    params: dict,
    *,
    ch: ChClient,
    prom: PromClient,
    store: UserStore,
    teams_by_account_uuid: dict[str, str],
    teams_by_enduser_id: dict[str, str],
) -> dict:
    spec = parse_query(params, store=store)
    spec = scope_to_filter(spec, ctx)

    limit = int(params.get("limit", "50"))
    offset = int(params.get("offset", "0"))

    if spec.deny_all:
        return {"items": [], "total": 0, "limit": limit, "offset": offset}

    is_cowork = spec.source == "claude_desktop_cowork"
    team_filter = spec.team

    # For Cowork team filter, we strip team from the SQL builder (since the
    # SQL maps team to an event resource-attr that doesn't carry per-user
    # team) and post-filter via the Postgres-derived map.
    sql_spec = spec
    if is_cowork and team_filter is not None:
        # Build a spec copy without team for the SQL path.
        from dataclasses import replace

        sql_spec = replace(spec, team=None)

    # GH #28: don't filter to user_prompt before aggregating — that made
    # `events` undercount as "user-prompt count" instead of the total
    # telemetry rows the column name implies. Group across all events for
    # the session, surface both the total (`events`) and the prompt count
    # (`prompts`) so the panel can show either signal without ambiguity.
    #
    # Group at session_id granularity ONLY. Codex review caught that
    # bundling user_id/account_uuid/enduser_id into GROUP BY split a single
    # session into multiple rows whenever the identity attributes weren't
    # stable across all the session's events (e.g. Claude Code starts
    # anonymous, signs in mid-session, emits later events with account_uuid
    # set). Use `any()` / `anyIf(... != '')` to pick a single representative
    # identity value per session — sessions with partial identity now
    # render as one row with accurate `events` totals.
    base = (
        "SELECT session_id, "
        "any(user_id) AS user_id, "
        "anyIf(account_uuid, account_uuid != '') AS account_uuid, "
        "anyIf(enduser_id, enduser_id != '') AS enduser_id, "
        "min(Timestamp) AS started, max(Timestamp) AS ended, "
        "count() AS events, "
        "countIf(event_name = 'claude_code.user_prompt') AS prompts "
        "FROM cfo.claude_events"
    )
    sql, sql_params = ch_build(
        sql_spec,
        base,
        event_names=[],
    )
    sql = (
        sql
        + " GROUP BY session_id"
        # HAVING preserves the previous "session has at least one prompt"
        # contract — a session is something a human started, not a CI bot
        # spraying api_request events. Drop the HAVING to broaden later.
        + " HAVING prompts > 0"
        + " ORDER BY started DESC"
    )
    rows = ch.execute(sql, sql_params)

    # Post-filter the Cowork two-paths team join.
    if is_cowork and team_filter is not None:
        filtered = []
        for r in rows:
            acc = r.get("account_uuid") or ""
            eu = r.get("enduser_id") or ""
            row_team = (
                teams_by_account_uuid.get(acc)
                or teams_by_enduser_id.get(eu)
            )
            if row_team == team_filter:
                filtered.append(r)
        rows = filtered

    total = len(rows)
    paged = rows[offset : offset + limit]

    return {
        "items": paged,
        "total": total,
        "limit": limit,
        "offset": offset,
    }
