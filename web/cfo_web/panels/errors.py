"""/api/errors — drill-down on claude_code.api_error events.

Returns recent error events with model + error_type + status_code so the
dashboard can render a list panel instead of just a top-line count. Closes
the "8 errors — but which?" gap on the KPI tile.
"""

from __future__ import annotations

from cfo_web.ch_client import ChClient
from cfo_web.ch_query import build as ch_build
from cfo_web.filters import parse_query
from cfo_web.scope import AuthCtx, scope_to_filter
from cfo_web.users import UserStore


def errors(
    ctx: AuthCtx,
    params: dict,
    *,
    ch: ChClient,
    store: UserStore,
) -> dict:
    spec = parse_query(params, store=store)
    spec = scope_to_filter(spec, ctx)

    # Non-numeric limit values must NOT 500 — fall back to the default
    # rather than blow up on a malformed query string.
    try:
        raw_limit = int(params.get("limit", "50"))
    except (TypeError, ValueError):
        raw_limit = 50
    limit = max(1, min(raw_limit, 200))

    if spec.deny_all:
        return {"items": [], "total": 0, "by_type": [], "by_model": []}

    # Recent items, newest first. ch_build adds WHERE clauses, so ORDER BY
    # + LIMIT must be concatenated AFTER the build call (sessions panel uses
    # the same pattern).
    list_base = (
        "SELECT Timestamp as ts, session_id, account_uuid, enduser_id, "
        "attributes['model'] AS model, "
        "attributes['error'] AS error_type, "
        "attributes['error_message'] AS message, "
        "attributes['status_code'] AS status_code "
        "FROM cfo.claude_events"
    )
    list_sql, list_params = ch_build(
        spec,
        list_base,
        event_names=["api_error"],
    )
    list_sql = f"{list_sql} ORDER BY ts DESC LIMIT {limit}"
    list_rows = ch.execute(list_sql, list_params)
    items = [
        {
            "ts": str(r.get("ts", "")),
            "session_id": r.get("session_id", "") or "",
            "user": r.get("account_uuid") or r.get("enduser_id") or "",
            "model": r.get("model") or "",
            "error_type": r.get("error_type") or "",
            "message": r.get("message") or "",
            "status_code": r.get("status_code") or "",
        }
        for r in list_rows
    ]

    # Totals.
    total_sql, total_params = ch_build(
        spec,
        "SELECT COUNT(*) AS n FROM cfo.claude_events",
        event_names=["api_error"],
    )
    total_rows = ch.execute(total_sql, total_params)
    total = int(total_rows[0]["n"]) if total_rows else 0

    # Buckets by error_type and by model so the panel can render two
    # bar-chart annotations alongside the list. Same ch_build-then-suffix
    # pattern as above.
    type_sql, type_params = ch_build(
        spec,
        "SELECT attributes['error'] AS k, COUNT(*) AS n FROM cfo.claude_events",
        event_names=["api_error"],
    )
    type_sql = f"{type_sql} GROUP BY k ORDER BY n DESC LIMIT 10"
    model_sql, model_params = ch_build(
        spec,
        "SELECT attributes['model'] AS k, COUNT(*) AS n FROM cfo.claude_events",
        event_names=["api_error"],
    )
    model_sql = f"{model_sql} GROUP BY k ORDER BY n DESC LIMIT 10"
    type_rows = ch.execute(type_sql, type_params)
    model_rows = ch.execute(model_sql, model_params)

    return {
        "items": items,
        "total": total,
        "by_type": [
            {"error_type": r.get("k") or "(unknown)", "count": int(r.get("n", 0))}
            for r in type_rows
        ],
        "by_model": [
            {"model": r.get("k") or "(unknown)", "count": int(r.get("n", 0))}
            for r in model_rows
        ],
    }
