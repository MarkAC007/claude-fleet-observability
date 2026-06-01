"""/api/hooks/activity — pair hook_execution_start with _complete to derive
duration percentiles + raw fire count."""

from __future__ import annotations

import math
from collections import defaultdict, deque
from datetime import datetime

from cfo_web.ch_client import ChClient
from cfo_web.ch_query import build as ch_build
from cfo_web.filters import parse_query
from cfo_web.prom_client import PromClient
from cfo_web.scope import AuthCtx, scope_to_filter
from cfo_web.users import UserStore


def _percentile(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    if len(s) == 1:
        return float(s[0])
    k = (len(s) - 1) * p
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return float(s[int(k)])
    return float(s[lo] + (s[hi] - s[lo]) * (k - lo))


def _parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def hooks_activity(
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
        return {"fires": 0, "pairs": 0, "p95_ms_paired": 0.0}

    sql, sql_params = ch_build(
        spec,
        (
            "SELECT event_name, session_id, Timestamp AS ts "
            "FROM cfo.claude_events"
        ),
        event_names=["hook_execution_start", "hook_execution_complete"],
    )
    sql = sql + " ORDER BY ts ASC"
    rows = ch.execute(sql, sql_params)

    fires = 0
    pairs = 0
    starts: dict[str, deque[str]] = defaultdict(deque)
    durations_ms: list[float] = []
    for r in rows:
        sid = r.get("session_id") or "_anon"
        ts = r.get("ts") or ""
        # event_name is the prefixed form in the claude_events column.
        name = r.get("event_name") or ""
        if name == "claude_code.hook_execution_start":
            fires += 1
            starts[sid].append(ts)
        elif name == "claude_code.hook_execution_complete":
            q = starts[sid]
            if q:
                t0 = q.popleft()
                try:
                    delta = (_parse_ts(ts) - _parse_ts(t0)).total_seconds()
                    if 0 <= delta <= 60.0:
                        durations_ms.append(delta * 1000.0)
                        pairs += 1
                except ValueError:
                    pass
    p95 = round(_percentile(durations_ms, 0.95), 1) if durations_ms else 0.0
    return {"fires": fires, "pairs": pairs, "p95_ms_paired": p95}
