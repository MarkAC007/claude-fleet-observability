"""/api/subagents/activity — what subagents ran, how big they got.

Each `subagent_completed` event carries:
  * agent_type (e.g. general-purpose, code-simplifier)
  * agent.source (built-in, user-defined) — shown as a representative
    sample via `any(...)`; stable per agent_type in practice
  * duration_ms
  * total_tokens
  * total_tool_uses
  * model
  * is_async

We aggregate by (agent_type, model) so the dashboard answers
"which subagents are expensive, on which model, for how long".
"""

from __future__ import annotations

from typing import Any

from cfo_web.ch_client import ChClient
from cfo_web.ch_query import build as ch_build
from cfo_web.filters import parse_query
from cfo_web.scope import AuthCtx, scope_to_filter
from cfo_web.users import UserStore


_BASE = (
    "SELECT "
    "LogAttributes['agent_type']     AS agent_type, "
    "LogAttributes['agent.source']   AS source, "
    "LogAttributes['model']          AS model, "
    "toFloat64OrZero(LogAttributes['duration_ms'])     AS duration_ms, "
    "toFloat64OrZero(LogAttributes['total_tokens'])    AS tokens, "
    "toFloat64OrZero(LogAttributes['total_tool_uses']) AS tool_uses, "
    "LogAttributes['user.account_uuid'] AS user_account_uuid, "
    "LogAttributes['session.id']        AS session_id "
    "FROM cfo.claude_events"
)


def subagents(
    ctx: AuthCtx,
    params: dict,
    *,
    ch: ChClient,
    store: UserStore,
) -> dict[str, Any]:
    spec = parse_query(params, store=store)
    spec = scope_to_filter(spec, ctx)

    if spec.deny_all:
        return {"items": [], "total_runs": 0, "total_tokens": 0}

    base_sql, sql_params = ch_build(
        spec, _BASE, event_names=["subagent_completed"]
    )
    final = (
        f"WITH runs AS ({base_sql}) "
        "SELECT "
        "agent_type, "
        "any(source) AS source, "
        "model, "
        "count() AS runs, "
        "uniq(session_id)        AS sessions, "
        "uniq(user_account_uuid) AS users, "
        "toUInt64(sum(tokens))   AS total_tokens, "
        "toUInt64(sum(tool_uses)) AS total_tool_uses, "
        "toUInt64(round(avg(duration_ms))) AS avg_duration_ms, "
        "toUInt64(quantile(0.95)(duration_ms)) AS p95_duration_ms "
        "FROM runs "
        "WHERE agent_type != '' "
        "GROUP BY agent_type, model "
        "ORDER BY runs DESC, total_tokens DESC "
        "LIMIT 50"
    )
    rows = ch.execute(final, sql_params)
    items = [
        {
            "agent_type": r.get("agent_type") or "",
            "source": r.get("source") or "",
            "model": r.get("model") or "",
            "runs": int(r.get("runs") or 0),
            "sessions": int(r.get("sessions") or 0),
            "users": int(r.get("users") or 0),
            "total_tokens": int(r.get("total_tokens") or 0),
            "total_tool_uses": int(r.get("total_tool_uses") or 0),
            "avg_duration_ms": int(r.get("avg_duration_ms") or 0),
            "p95_duration_ms": int(r.get("p95_duration_ms") or 0),
        }
        for r in rows
    ]
    # Fleet-wide totals from a fresh query so a > 50-group fleet doesn't
    # under-report the headline numbers (codex finding 2026-06-04).
    totals_base, totals_params = ch_build(
        spec, _BASE, event_names=["subagent_completed"]
    )
    totals_sql = (
        f"WITH runs AS ({totals_base}) "
        "SELECT count() AS runs, toUInt64(sum(tokens)) AS tokens FROM runs "
        "WHERE agent_type != ''"
    )
    totals_rows = ch.execute(totals_sql, totals_params)
    if totals_rows:
        total_runs = int(totals_rows[0].get("runs") or 0)
        total_tokens = int(totals_rows[0].get("tokens") or 0)
    else:
        total_runs = 0
        total_tokens = 0

    return {
        "items": items,
        "total_runs": total_runs,
        "total_tokens": total_tokens,
    }
