"""/api/usage/tokens — token usage from Prometheus.

Returns:
  * `daily`        — per-day total tokens (back-compat sparkline shape).
  * `daily_by_type`— per-day breakdown over the Anthropic `type` label
    (input / output / cacheCreation / cacheRead). Lets the dashboard
    render a stacked area chart that shows cache effectiveness, which
    is the most operationally interesting view of token spend.
  * `totals`       — total + per-type totals.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from cfo_web.ch_client import ChClient
from cfo_web.filters import parse_query
from cfo_web.prom_client import PromClient
from cfo_web.prom_query import build as prom_build
from cfo_web.scope import AuthCtx, scope_to_filter
from cfo_web.users import UserStore


# The Anthropic OTel exporter labels each token sample with one of these
# `type` values. Keep the set explicit so a previously-unknown type from
# a future Anthropic release surfaces under `unknown` rather than getting
# silently merged into one of the existing buckets.
_KNOWN_TYPES = {"input", "output", "cacheCreation", "cacheRead"}


def _classify(label_type: str) -> str:
    return label_type if label_type in _KNOWN_TYPES else "unknown"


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
        return {
            "daily": [],
            "daily_by_type": [],
            "totals": {"total_tokens": 0, "by_type": {}},
        }

    promql, s, e, step = prom_build(spec, metric="token_usage")
    rows = prom.query_range(promql, start=s, end=e, step=step)

    # Aggregate to per-day buckets in UTC, summed and split by type.
    by_day: dict[str, float] = defaultdict(float)
    by_day_type: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    totals_by_type: dict[str, float] = defaultdict(float)
    total = 0.0
    for series in rows:
        ttype = _classify((series.get("metric") or {}).get("type", ""))
        for ts_str, val_str in series.get("values") or []:
            try:
                ts = float(ts_str)
                v = float(val_str)
            except (TypeError, ValueError):
                continue
            day = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
            by_day[day] += v
            by_day_type[day][ttype] += v
            totals_by_type[ttype] += v
            total += v

    daily = [{"date": d, "tokens": int(v)} for d, v in sorted(by_day.items())]
    daily_by_type = [
        {"date": d, **{k: int(v) for k, v in sorted(by_day_type[d].items())}}
        for d in sorted(by_day_type)
    ]
    return {
        "daily": daily,
        "daily_by_type": daily_by_type,
        "totals": {
            "total_tokens": int(total),
            "by_type": {k: int(v) for k, v in totals_by_type.items()},
        },
    }
