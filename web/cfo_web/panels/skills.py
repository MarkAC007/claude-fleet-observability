"""/api/skills/activity — what skills got used, by whom, at what cost.

Joins claude_code.skill_activated events to claude_code.api_request events
on the `prompt.id` attribute (every api_request fired during the prompt
that activated this skill rolls up its tokens and cost to the skill).

Attribution model: if multiple skills fire inside the same prompt — e.g.
a parent skill that nests a child skill — both skills get credited the
full per-prompt cost and tokens. That overcounts the absolute sum but
preserves "which skills participated in spend X" which is the question
operators ask first. Documented loudly on the panel response so dashboards
can label it.

Why ClickHouse and not Prometheus: Prom only carries aggregate counters
labelled by `user`/`type`; the per-prompt + per-skill join needs the raw
event store.
"""

from __future__ import annotations

from typing import Any

from cfo_web.ch_client import ChClient
from cfo_web.ch_query import build as ch_build
from cfo_web.filters import parse_query
from cfo_web.scope import AuthCtx, scope_to_filter
from cfo_web.users import UserStore


def _rewrite_params(
    sql: str, params: dict[str, Any], *, prefix: str
) -> tuple[dict[str, Any], str]:
    """Re-key every param with `prefix` and rewrite every %(key)s
    reference in the SQL to match. ch_build returns positional keys
    (event_name_0, scope_account_uuid_0, …) that collide when two
    CTEs share a query namespace."""
    new_params: dict[str, Any] = {}
    new_sql = sql
    for k, v in params.items():
        new_key = f"{prefix}{k}"
        new_params[new_key] = v
        new_sql = new_sql.replace(f"%({k})s", f"%({new_key})s")
    return new_params, new_sql


_BASE_SKILL = (
    "SELECT "
    "LogAttributes['skill.name'] AS skill_name, "
    "LogAttributes['prompt.id']  AS prompt_id, "
    "LogAttributes['session.id'] AS session_id, "
    "LogAttributes['invocation_trigger'] AS trigger "
    "FROM cfo.claude_events"
)

_BASE_PROMPT_TOTALS = (
    "SELECT "
    "LogAttributes['prompt.id'] AS prompt_id, "
    "sum(toFloat64OrZero(LogAttributes['cost_usd'])) AS cost_usd, "
    "sum(toFloat64OrZero(LogAttributes['input_tokens']) "
    "  + toFloat64OrZero(LogAttributes['output_tokens'])) AS tokens "
    "FROM cfo.claude_events"
)


def skills(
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
            "total_skills_overall": 0,
            "attribution_note": "denied",
        }

    skill_sql, skill_params = ch_build(
        spec, _BASE_SKILL, event_names=["skill_activated"]
    )
    # The prompt-totals CTE uses the same scope + range filter so cost
    # attribution stays inside the same time window the operator chose.
    prompt_sql_base, prompt_params = ch_build(
        spec,
        _BASE_PROMPT_TOTALS,
        event_names=["api_request"],
    )
    prompt_sql = f"{prompt_sql_base} GROUP BY prompt_id"

    # ch_build uses positional keys like event_name_0 / scope_account_uuid_0
    # for both calls — they collide when merged. Namespace each CTE's
    # params with its own prefix and rewrite the SQL to match.
    skill_ns, skill_sql = _rewrite_params(skill_sql, skill_params, prefix="sk_")
    prompt_ns, prompt_sql = _rewrite_params(prompt_sql, prompt_params, prefix="pt_")
    merged: dict[str, Any] = {**skill_ns, **prompt_ns}

    final = (
        f"WITH skill_acts AS ({skill_sql}), "
        f"prompt_totals AS ({prompt_sql}) "
        "SELECT "
        "sk.skill_name AS skill, "
        "sk.trigger AS trigger, "
        "count() AS invocations, "
        "uniq(sk.session_id) AS sessions, "
        "round(sum(coalesce(pt.cost_usd, 0)), 4) AS cost_usd, "
        "toUInt64(sum(coalesce(pt.tokens, 0))) AS tokens "
        "FROM skill_acts sk "
        "LEFT JOIN prompt_totals pt USING prompt_id "
        "WHERE sk.skill_name != '' "
        "GROUP BY skill, trigger "
        "ORDER BY invocations DESC, cost_usd DESC "
        "LIMIT 50"
    )

    rows = ch.execute(final, merged)
    items = [
        {
            "skill": (r.get("skill") or "").strip(),
            "trigger": (r.get("trigger") or "") or "(unknown)",
            "invocations": int(r.get("invocations") or 0),
            "sessions": int(r.get("sessions") or 0),
            "cost_usd": float(r.get("cost_usd") or 0.0),
            "tokens": int(r.get("tokens") or 0),
        }
        for r in rows
    ]

    # total_skills_overall is computed independently of the LIMIT 50
    # applied to `items` so a fleet with >50 distinct skills doesn't
    # mislead the operator into reading "N distinct" as the whole truth
    # (codex finding 2026-06-04).
    total_sql, total_params = ch_build(
        spec, _BASE_SKILL, event_names=["skill_activated"]
    )
    total_sql = (
        "SELECT uniqExact(LogAttributes['skill.name']) AS n "
        "FROM cfo.claude_events"
        + total_sql[len(_BASE_SKILL) :]
        + " AND LogAttributes['skill.name'] != ''"
    )
    total_rows = ch.execute(total_sql, total_params)
    total_skills_overall = int(total_rows[0]["n"]) if total_rows else 0

    return {
        "items": items,
        "shown": len(items),
        "total_skills_overall": total_skills_overall,
        "truncated": total_skills_overall > len({i["skill"] for i in items}),
        "attribution_note": (
            "If multiple skills activate inside one prompt, each is credited "
            "the full per-prompt cost + tokens. Counts are exact; cost/tokens "
            "may over-attribute on nested-skill prompts."
        ),
    }
