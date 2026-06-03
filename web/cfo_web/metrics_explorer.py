"""Admin-only metrics explorer + host-label enumerator.

Two endpoints registered on the FastAPI app:

  GET  /api/admin/metrics/lookup?name=<metric_name>
       → admin only; looks up a single Prometheus metric by name, returns
         every series + its current value. Used to verify custom probes
         (e.g. jeff_verification_probe_ratio) that don't sit on the
         dashboard panels.

  GET  /api/filters/hosts
       → any authenticated user; returns the distinct host_name values
         currently observed by Prometheus so the filter bar can populate
         a dropdown.

The lookup endpoint validates the metric name against the Prometheus
identifier syntax — no PromQL expression is accepted, so an operator
cannot run an arbitrary `up{job="foo"} or vector(1)` style query through
this surface.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request


# Prometheus metric/label name syntax: [a-zA-Z_:][a-zA-Z0-9_:]*
# We disallow `:` in lookups because rule-generated series with colons are
# rarely what an operator wants to verify, and dropping it keeps the input
# unambiguously a bare metric name.
METRIC_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


router = APIRouter(prefix="/api")


def _is_admin(request: Request) -> bool:
    """Caddy forwards X-Auth-Role on every authenticated request."""
    return request.headers.get("X-Auth-Role", "") == "admin"


@router.get("/admin/metrics/lookup")
def metrics_lookup(
    request: Request,
    name: str = Query(..., description="Bare Prometheus metric name"),
) -> dict[str, Any]:
    if not _is_admin(request):
        raise HTTPException(status_code=403, detail="admin only")
    if not METRIC_NAME_RE.match(name):
        raise HTTPException(
            status_code=400,
            detail=(
                "invalid metric name; must match [a-zA-Z_][a-zA-Z0-9_]* "
                "(no PromQL operators, no label selectors)"
            ),
        )

    # Lazy import so the panel-test path doesn't pay for panel_dependencies.
    from cfo_web.wiring import panel_dependencies

    prom = panel_dependencies()["prom"]
    rows = prom.instant(name)
    stale = False
    if not rows:
        # Fall back to last_over_time[1h] so a one-shot probe (e.g. a
        # verification ping) still surfaces after Prometheus's default
        # 5-minute staleness window kicks the series out of instant
        # queries. We flag stale=true so the UI can label the value as
        # "last seen", not "live".
        rows = prom.instant(f"last_over_time({name}[1h])")
        stale = bool(rows)
    out_series: list[dict[str, Any]] = []
    for r in rows:
        metric = r.get("metric") or {}
        value = r.get("value") or [None, ""]
        out_series.append(
            {
                "labels": {k: v for k, v in metric.items() if k != "__name__"},
                "value": value[1] if len(value) >= 2 else "",
                "ts": value[0] if len(value) >= 1 else None,
            }
        )
    return {
        "name": name,
        "series_count": len(out_series),
        "stale": stale,
        "series": out_series,
    }


@router.get("/filters/hosts")
def filters_hosts(request: Request) -> dict[str, list[str]]:
    """List of distinct host_name values currently observed. Admin only —
    fleet hostnames frequently embed user names and internal topology
    (e.g. `alice-macbook`, `bastion-east-1`); we don't expose them to
    members/viewers (codex review, 2026-06-03)."""
    if not _is_admin(request):
        raise HTTPException(status_code=403, detail="admin only")
    from cfo_web.wiring import panel_dependencies

    prom = panel_dependencies()["prom"]
    hosts = sorted(set(prom.label_values("host_name")))
    return {"hosts": hosts}
