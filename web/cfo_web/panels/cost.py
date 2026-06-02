"""/api/cost — surfaces claude_code_cost_usage_USD_total from Prometheus.

Three views in one endpoint:
  * `total`  — sum across the filter window.
  * `daily`  — time-series, [(ts, usd), ...] for sparklines / area charts.
  * `top_users` — sum by `user_account_uuid` / `enduser_id` (admin scope
    only; member scope just gets their own row).

Single highest-value metric for an enterprise deployment — surfaces the
"what is this costing me?" question on the dashboard rather than burying
it inside Prom queries.
"""

from __future__ import annotations

from cfo_web.filters import parse_query
from cfo_web.prom_client import PromClient
from cfo_web.prom_query import build as prom_build
from cfo_web.scope import AuthCtx, scope_to_filter
from cfo_web.users import UserStore


def _series_to_daily(rows: list[dict]) -> list[dict]:
    """Reduce a Prometheus query_range result into [{ts, value}, ...] with
    one entry per bucket. Sums across series for each bucket so a multi-
    user / multi-team result still produces a single time-axis."""
    bucket_sums: dict[str, float] = {}
    for series in rows:
        for ts, val in series.get("values") or []:
            try:
                bucket_sums[str(ts)] = bucket_sums.get(str(ts), 0.0) + float(val)
            except (TypeError, ValueError):
                continue
    return [
        {"ts": ts, "usd": round(v, 4)}
        for ts, v in sorted(bucket_sums.items(), key=lambda x: float(x[0]))
    ]


def _last_per_series(rows: list[dict]) -> float:
    """Sum the LAST bucket value across all series. Counter total."""
    total = 0.0
    for series in rows:
        values = series.get("values") or []
        if not values:
            continue
        try:
            total += float(values[-1][1])
        except (TypeError, ValueError, IndexError):
            continue
    return total


def _group_by_user(rows: list[dict], limit: int = 20) -> list[dict]:
    """Reduce Prometheus series → [{user, usd}] using the user_account_uuid
    label (or enduser_id when present). Returns top-`limit` by spend."""
    by_user: dict[str, float] = {}
    for series in rows:
        labels = series.get("metric") or {}
        key = (
            labels.get("user_account_uuid")
            or labels.get("enduser_id")
            or "unknown"
        )
        values = series.get("values") or []
        if not values:
            continue
        try:
            by_user[key] = by_user.get(key, 0.0) + float(values[-1][1])
        except (TypeError, ValueError, IndexError):
            continue
    sorted_pairs = sorted(by_user.items(), key=lambda kv: kv[1], reverse=True)[:limit]
    return [{"user": k, "usd": round(v, 4)} for k, v in sorted_pairs]


def cost(
    ctx: AuthCtx,
    params: dict,
    *,
    prom: PromClient,
    store: UserStore,
) -> dict:
    spec = parse_query(params, store=store)
    spec = scope_to_filter(spec, ctx)

    if spec.deny_all:
        return {"total_usd": 0.0, "daily": [], "top_users": [], "scope": "denied"}

    promql, s, e, step = prom_build(spec, metric="cost_usage")
    rows = prom.query_range(promql, start=s, end=e, step=step)

    return {
        "total_usd": round(_last_per_series(rows), 4),
        "daily": _series_to_daily(rows),
        # Only admins see fleet-wide top spenders; members only see their own.
        "top_users": _group_by_user(rows) if ctx.role == "admin" else [],
    }
