"""/api/usage/tokens — token usage from Prometheus."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from cfo_web.ch_client import ChClient
from cfo_web.filters import parse_query
from cfo_web.prom_client import PromClient
from cfo_web.prom_query import build as prom_build
from cfo_web.scope import AuthCtx, scope_to_filter
from cfo_web.users import UserStore


def usage_tokens(
    ctx: AuthCtx,
    params: dict,
    *,
    ch: ChClient,
    prom: PromClient,
    store: UserStore,
) -> dict:
    spec = parse_query(params, store=store)
    spec = scope_to_filter(spec, ctx)

    if spec.deny_all:
        return {"daily": [], "totals": {"total_tokens": 0}}

    promql, s, e, step = prom_build(spec, metric="token_usage")
    rows = prom.query_range(promql, start=s, end=e, step=step)

    # Aggregate to per-day buckets in UTC.
    by_day: dict[str, float] = defaultdict(float)
    total = 0.0
    for series in rows:
        for ts_str, val_str in series.get("values") or []:
            try:
                ts = float(ts_str)
                v = float(val_str)
            except (TypeError, ValueError):
                continue
            day = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
            by_day[day] += v
            total += v

    daily = [
        {"date": d, "tokens": int(v)} for d, v in sorted(by_day.items())
    ]
    return {"daily": daily, "totals": {"total_tokens": int(total)}}
