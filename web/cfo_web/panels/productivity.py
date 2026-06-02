"""/api/productivity — multi-metric Prometheus PromQL fanout."""

from __future__ import annotations

from cfo_web.ch_client import ChClient
from cfo_web.filters import parse_query
from cfo_web.prom_client import PromClient
from cfo_web.prom_query import build as prom_build
from cfo_web.scope import AuthCtx, scope_to_filter
from cfo_web.users import UserStore


def _scalar(rows: list[dict]) -> float:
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


_METRIC_TO_FIELD = {
    "commit_count": "commits",
    "pull_request_count": "pull_requests",
    "lines_of_code": "lines_of_code",
}


def productivity(
    ctx: AuthCtx,
    params: dict,
    *,
    ch: ChClient,
    prom: PromClient,
    store: UserStore,
) -> dict:
    spec = parse_query(params, store=store)
    spec = scope_to_filter(spec, ctx)

    out: dict[str, int] = {field: 0 for field in _METRIC_TO_FIELD.values()}
    if spec.deny_all:
        return out

    for metric, field in _METRIC_TO_FIELD.items():
        promql, s, e, step = prom_build(spec, metric=metric)
        rows = prom.query_range(promql, start=s, end=e, step=step)
        out[field] = int(_scalar(rows))
    return out
