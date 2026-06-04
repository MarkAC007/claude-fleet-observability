"""/api/plugins/deployed — what plugins are installed across the fleet.

Aggregates claude_code.plugin_loaded events. Each row is one
(plugin.name, plugin.version, marketplace.name) triple with:
  * unique users (distinct user_account_uuid)
  * unique sessions
  * total load events
  * has_hooks / has_mcp / skill_path_count (latest sample)

The aggregation matches the question "which plugins are deployed on
which version, and where are users running them" — not a per-event
firehose. Caller scopes (range, host, team, user) apply.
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
    "LogAttributes['plugin.name']      AS plugin_name, "
    "LogAttributes['plugin.version']   AS plugin_version, "
    "LogAttributes['marketplace.name'] AS marketplace, "
    "LogAttributes['plugin.scope']     AS scope, "
    "LogAttributes['has_hooks']        AS has_hooks, "
    "LogAttributes['has_mcp']          AS has_mcp, "
    "LogAttributes['skill_path_count'] AS skill_path_count, "
    "LogAttributes['user.account_uuid'] AS user_account_uuid, "
    "LogAttributes['session.id']        AS session_id "
    "FROM cfo.claude_events"
)


def plugins(
    ctx: AuthCtx,
    params: dict,
    *,
    ch: ChClient,
    store: UserStore,
) -> dict[str, Any]:
    spec = parse_query(params, store=store)
    spec = scope_to_filter(spec, ctx)

    if spec.deny_all:
        return {"items": [], "total_plugins": 0}

    base_sql, sql_params = ch_build(spec, _BASE, event_names=["plugin_loaded"])

    # The aggregation lives in an outer SELECT so the WHERE / scope
    # clauses applied by ch_build keep their parameter bindings.
    final = (
        f"WITH plugin_events AS ({base_sql}) "
        "SELECT "
        "plugin_name AS plugin, "
        "plugin_version AS version, "
        "marketplace, "
        "scope, "
        "any(has_hooks)        AS has_hooks, "
        "any(has_mcp)          AS has_mcp, "
        "any(skill_path_count) AS skill_path_count, "
        "count() AS loads, "
        "uniq(user_account_uuid) AS users, "
        "uniq(session_id) AS sessions "
        "FROM plugin_events "
        "WHERE plugin_name != '' "
        "GROUP BY plugin, version, marketplace, scope "
        "ORDER BY loads DESC, plugin "
        "LIMIT 100"
    )

    rows = ch.execute(final, sql_params)
    items = [
        {
            "plugin": r.get("plugin") or "",
            "version": r.get("version") or "",
            "marketplace": r.get("marketplace") or "",
            "scope": r.get("scope") or "",
            "has_hooks": _bool(r.get("has_hooks")),
            "has_mcp": _bool(r.get("has_mcp")),
            "skill_path_count": int(r.get("skill_path_count") or 0),
            "loads": int(r.get("loads") or 0),
            "users": int(r.get("users") or 0),
            "sessions": int(r.get("sessions") or 0),
        }
        for r in rows
    ]

    # Distinct (plugin, version) pairs is the operationally interesting
    # 'inventory' count — useful for "we have 12 plugins deployed across
    # 4 versions" framing without making the operator sum the table.
    distinct_pairs = {(i["plugin"], i["version"]) for i in items}
    distinct_plugins = {i["plugin"] for i in items}

    return {
        "items": items,
        "total_pairs": len(distinct_pairs),
        "total_plugins": len(distinct_plugins),
    }


def _bool(raw: Any) -> bool:
    """OTLP boolean attributes arrive as strings ('true' / 'false')."""
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.strip().lower() == "true"
    return False
