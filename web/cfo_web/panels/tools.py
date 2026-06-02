"""/api/tools/latency + /api/tools/edit-acceptance panels.

`latency` reads `claude_code.tool_result` durations from ClickHouse and emits
per-tool p50 / p95 / max + call count.

`edit_acceptance` reads `claude_code.tool_decision` for Edit/Write/MultiEdit/
NotebookEdit and emits the accept/reject ratio per tool.
"""

from __future__ import annotations

import math
from collections import defaultdict

from cfo_web.ch_client import ChClient
from cfo_web.ch_query import build as ch_build
from cfo_web.filters import parse_query
from cfo_web.prom_client import PromClient
from cfo_web.scope import AuthCtx, scope_to_filter
from cfo_web.users import UserStore

_EDIT_TOOLS = ("Edit", "MultiEdit", "Write", "NotebookEdit")
_ACCEPT_VALUES = {"accept", "accepted", "approved"}
_REJECT_VALUES = {"reject", "rejected", "denied"}


def _percentile(sorted_xs: list[float], p: float) -> float:
    if not sorted_xs:
        return 0.0
    if len(sorted_xs) == 1:
        return float(sorted_xs[0])
    k = (len(sorted_xs) - 1) * p
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return float(sorted_xs[int(k)])
    return float(sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (k - lo))


def latency(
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
        return {"tools": []}

    sql, sql_params = ch_build(
        spec,
        (
            "SELECT attributes['tool_name'] AS tool_name, "
            "toFloat64(attributes['duration_ms']) AS duration_ms "
            "FROM cfo.claude_events"
        ),
        event_names=["tool_result"],
    )
    rows = ch.execute(sql, sql_params)

    by_tool: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        name = r.get("tool_name") or ""
        try:
            dur = float(r.get("duration_ms") or 0)
        except (TypeError, ValueError):
            continue
        if dur > 0:
            by_tool[name].append(dur)

    tools = []
    for name, ds in by_tool.items():
        ds.sort()
        tools.append(
            {
                "tool_name": name,
                "calls": len(ds),
                "p50_ms": round(_percentile(ds, 0.50), 1),
                "p95_ms": round(_percentile(ds, 0.95), 1),
                "max_ms": round(max(ds), 1),
            }
        )
    tools.sort(key=lambda x: x["p95_ms"], reverse=True)
    return {"tools": tools}


def edit_acceptance(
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
        return {"tools": []}

    sql, sql_params = ch_build(
        spec,
        (
            "SELECT attributes['tool_name'] AS tool_name, "
            "attributes['decision'] AS decision "
            "FROM cfo.claude_events"
        ),
        event_names=["tool_decision"],
    )
    rows = ch.execute(sql, sql_params)

    counts: dict[str, dict[str, int]] = defaultdict(lambda: {"accept": 0, "reject": 0})
    for r in rows:
        name = r.get("tool_name") or ""
        if name not in _EDIT_TOOLS:
            continue
        dec = (r.get("decision") or "").lower()
        if dec in _ACCEPT_VALUES:
            counts[name]["accept"] += 1
        elif dec in _REJECT_VALUES:
            counts[name]["reject"] += 1

    out = []
    for name, c in counts.items():
        total = c["accept"] + c["reject"]
        rate = round(c["accept"] / total, 4) if total else 0.0
        out.append(
            {
                "tool_name": name,
                "accept": c["accept"],
                "reject": c["reject"],
                "accept_rate": rate,
            }
        )
    return {"tools": out}
