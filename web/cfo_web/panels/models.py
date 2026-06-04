"""/api/models/usage — per-model cost + tokens + latency.

Aggregates claude_code.api_request events by model. Answers the
operationally important "are we burning Opus dollars where Sonnet would
do" question — at a glance, with the ability to drill down by host/user
via the standard filter bar.
"""

from __future__ import annotations

from typing import Any

from cfo_web.ch_client import ChClient
from cfo_web.ch_query import build as ch_build
from cfo_web.filters import parse_query
from cfo_web.pricing import lookup as pricing_lookup
from cfo_web.scope import AuthCtx, scope_to_filter
from cfo_web.users import UserStore


_BASE = (
    "SELECT "
    "LogAttributes['model']        AS model, "
    "toFloat64OrZero(LogAttributes['cost_usd'])             AS cost_usd, "
    "toFloat64OrZero(LogAttributes['input_tokens'])         AS input_tokens, "
    "toFloat64OrZero(LogAttributes['output_tokens'])        AS output_tokens, "
    "toFloat64OrZero(LogAttributes['cache_read_tokens'])    AS cache_read_tokens, "
    "toFloat64OrZero(LogAttributes['cache_creation_tokens']) AS cache_creation_tokens, "
    "toFloat64OrZero(LogAttributes['duration_ms'])          AS duration_ms, "
    "LogAttributes['session.id'] AS session_id, "
    "LogAttributes['user.account_uuid'] AS user_account_uuid "
    "FROM cfo.claude_events"
)


def models(
    ctx: AuthCtx,
    params: dict,
    *,
    ch: ChClient,
    store: UserStore,
) -> dict[str, Any]:
    spec = parse_query(params, store=store)
    spec = scope_to_filter(spec, ctx)

    if spec.deny_all:
        return {
            "items": [],
            "total_cost_usd": 0.0,
            "total_tokens": 0,
            "blended_cost_per_mtok": 0.0,
        }

    base_sql, sql_params = ch_build(spec, _BASE, event_names=["api_request"])
    final = (
        f"WITH reqs AS ({base_sql}) "
        "SELECT "
        "model, "
        "count() AS requests, "
        "uniq(session_id)        AS sessions, "
        "uniq(user_account_uuid) AS users, "
        "round(sum(cost_usd), 4)              AS cost_usd, "
        "toUInt64(sum(input_tokens))          AS input_tokens, "
        "toUInt64(sum(output_tokens))         AS output_tokens, "
        "toUInt64(sum(cache_read_tokens))     AS cache_read_tokens, "
        "toUInt64(sum(cache_creation_tokens)) AS cache_creation_tokens, "
        "toUInt64(round(avg(duration_ms)))    AS avg_duration_ms, "
        "toUInt64(quantile(0.95)(duration_ms)) AS p95_duration_ms "
        "FROM reqs "
        "WHERE model != '' "
        "GROUP BY model "
        "ORDER BY cost_usd DESC "
        "LIMIT 50"
    )
    rows = ch.execute(final, sql_params)
    items = []
    for r in rows:
        model_name = r.get("model") or ""
        input_tok = int(r.get("input_tokens") or 0)
        output_tok = int(r.get("output_tokens") or 0)
        cache_read_tok = int(r.get("cache_read_tokens") or 0)
        cache_creation_tok = int(r.get("cache_creation_tokens") or 0)
        cost_usd = float(r.get("cost_usd") or 0.0)
        total_tok = input_tok + output_tok + cache_read_tok + cache_creation_tok
        # List rates from the static pricing table — these are the per-class
        # $ / 1M tokens Anthropic publishes. The OTLP cost_usd already uses
        # these under the hood, so this is the same number rendered split
        # out by class instead of blended. Unknown model -> None so the UI
        # can render "—" rather than fabricate a rate.
        rates = pricing_lookup(model_name)
        # Observed blended rate from the actual cost / tokens this model
        # accrued in the filtered window. Useful sanity check against the
        # static table and the only available signal for unknown models.
        observed_blended = (cost_usd / total_tok * 1_000_000) if total_tok else 0.0
        items.append(
            {
                "model": model_name,
                "requests": int(r.get("requests") or 0),
                "sessions": int(r.get("sessions") or 0),
                "users": int(r.get("users") or 0),
                "cost_usd": cost_usd,
                "input_tokens": input_tok,
                "output_tokens": output_tok,
                "cache_read_tokens": cache_read_tok,
                "cache_creation_tokens": cache_creation_tok,
                "avg_duration_ms": int(r.get("avg_duration_ms") or 0),
                "p95_duration_ms": int(r.get("p95_duration_ms") or 0),
                "rate_input_per_mtok": rates.input if rates else None,
                "rate_output_per_mtok": rates.output if rates else None,
                "rate_cache_read_per_mtok": rates.cache_read if rates else None,
                "rate_cache_creation_per_mtok": rates.cache_creation if rates else None,
                "observed_blended_per_mtok": round(observed_blended, 4),
            }
        )
    # Fleet-wide totals from a fresh query so a > 50-model fleet doesn't
    # under-report cost / tokens (codex finding 2026-06-04). Operationally
    # important here: the headline cost figure is the budget number.
    totals_base, totals_params = ch_build(
        spec, _BASE, event_names=["api_request"]
    )
    totals_sql = (
        f"WITH reqs AS ({totals_base}) "
        "SELECT "
        "round(sum(cost_usd), 4) AS cost_usd, "
        "toUInt64(sum(input_tokens) + sum(output_tokens) "
        "       + sum(cache_read_tokens) + sum(cache_creation_tokens)) AS tokens "
        "FROM reqs "
        "WHERE model != ''"
    )
    totals_rows = ch.execute(totals_sql, totals_params)
    if totals_rows:
        total_cost_usd = float(totals_rows[0].get("cost_usd") or 0.0)
        total_tokens = int(totals_rows[0].get("tokens") or 0)
    else:
        total_cost_usd = 0.0
        total_tokens = 0

    # Fleet-wide blended rate — single $/Mtok the operator can quote when
    # asked "what's our average burn rate per million tokens". Rendered in
    # the Models panel header next to the total cost.
    blended_per_mtok = (
        round(total_cost_usd / total_tokens * 1_000_000, 4)
        if total_tokens
        else 0.0
    )

    return {
        "items": items,
        "total_cost_usd": total_cost_usd,
        "total_tokens": total_tokens,
        "blended_cost_per_mtok": blended_per_mtok,
    }
