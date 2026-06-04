"""/api/summary panel.

KPI quartet: sessions / tokens / tools / errors + headline cost.

ALL five fields come from ClickHouse event counts so the KPI numbers
match the per-model / per-skill / per-session breakdowns the rest of
the dashboard renders. Earlier this used Prometheus counters for
tokens + cost — but those have severe scrape-window undercount issues
(observed ~85× off on live data on 2026-06-04) because Prom only
captures the last batch sent per scrape interval. The per-event store
is the ground truth.

  * sessions — `COUNT(DISTINCT session_id)` over user_prompt + tool_result
    + api_request + api_error events.
  * tokens   — `sum(input + output + cache_read + cache_creation)` over
    api_request events. Matches what the Models / Token Usage panels show.
  * cost_usd — `sum(cost_usd)` over api_request events. Matches Models +
    Cost panels exactly.
  * tools    — `COUNT(*)` over tool_result events.
  * errors   — `COUNT(*)` over api_error events.
"""

from __future__ import annotations

from cfo_web.ch_client import ChClient
from cfo_web.ch_query import build as ch_build
from cfo_web.filters import parse_query
from cfo_web.prom_client import PromClient
from cfo_web.scope import AuthCtx, scope_to_filter
from cfo_web.users import UserStore


def summary(
    ctx: AuthCtx,
    params: dict,
    *,
    ch: ChClient,
    prom: PromClient,  # kept in signature for backwards compat with wiring
    store: UserStore,
) -> dict:
    spec = parse_query(params, store=store)
    spec = scope_to_filter(spec, ctx)

    if spec.deny_all:
        return {
            "sessions": 0,
            "tokens": 0,
            "tools": 0,
            "errors": 0,
            "cost_usd": 0.0,
            "scope": "denied",
        }

    # api_request → tokens + cost (ground truth, per-event).
    #
    # Must match the Models panel's totals exactly. Models excludes rows with
    # empty model (`WHERE model != ''`) before summing, so we do the same here
    # via the same CTE shape — otherwise events that lack a model attribute
    # would inflate the KPI total above what the per-model breakdown shows.
    req_base_sql, req_params = ch_build(
        spec,
        "SELECT "
        "LogAttributes['model']        AS model, "
        "toFloat64OrZero(LogAttributes['cost_usd'])             AS cost_usd, "
        "toFloat64OrZero(LogAttributes['input_tokens'])         AS input_tokens, "
        "toFloat64OrZero(LogAttributes['output_tokens'])        AS output_tokens, "
        "toFloat64OrZero(LogAttributes['cache_read_tokens'])    AS cache_read_tokens, "
        "toFloat64OrZero(LogAttributes['cache_creation_tokens']) AS cache_creation_tokens "
        "FROM cfo.claude_events",
        event_names=["api_request"],
    )
    req_sql = (
        f"WITH reqs AS ({req_base_sql}) "
        "SELECT "
        "round(sum(cost_usd), 4) AS cost_usd, "
        "toUInt64(sum(input_tokens) + sum(output_tokens) "
        "       + sum(cache_read_tokens) + sum(cache_creation_tokens)) AS tokens "
        "FROM reqs "
        "WHERE model != ''"
    )
    # sessions — DISTINCT session_id across the activity-bearing events.
    sess_sql, sess_params = ch_build(
        spec,
        "SELECT COUNT(DISTINCT session_id) AS n FROM cfo.claude_events",
        event_names=["user_prompt", "tool_result", "api_request", "api_error"],
    )
    # tools + errors — straight COUNT(*) over the right event_name.
    tool_sql, tool_params = ch_build(
        spec,
        "SELECT COUNT(*) AS n FROM cfo.claude_events",
        event_names=["tool_result"],
    )
    err_sql, err_params = ch_build(
        spec,
        "SELECT COUNT(*) AS n FROM cfo.claude_events",
        event_names=["api_error"],
    )

    req_rows = ch.execute(req_sql, req_params)
    sess_rows = ch.execute(sess_sql, sess_params)
    tool_rows = ch.execute(tool_sql, tool_params)
    err_rows = ch.execute(err_sql, err_params)

    if req_rows:
        tokens = int(req_rows[0].get("tokens") or 0)
        cost_usd = float(req_rows[0].get("cost_usd") or 0.0)
    else:
        tokens = 0
        cost_usd = 0.0
    sessions = int(sess_rows[0]["n"]) if sess_rows else 0
    tools = int(tool_rows[0]["n"]) if tool_rows else 0
    errors = int(err_rows[0]["n"]) if err_rows else 0

    return {
        "sessions": sessions,
        "tokens": tokens,
        "tools": tools,
        "errors": errors,
        "cost_usd": cost_usd,
    }
