"""M8 — /api/audit-log query endpoint (admin-only). JSON + CSV exports.

DESIGN §11: `/api/audit-log` queries the dashboard-action audit log.
DESIGN §9: retention forever; no DELETE endpoint at any path.

Filters are a closed-set Pydantic model with `extra='forbid'` so unknown
keys are 422-rejected before the handler runs (memory:pattern). The
underlying AuditLogStore.query() does the work — same SQL for in-memory
and Postgres backends. CSV export reuses the same query path.
"""

from __future__ import annotations

import csv
import io
import json as _json
from dataclasses import asdict
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from cfo_web.audit_log import AuditLogRow, get_audit_log_store


router = APIRouter()


def _require_admin(request: Request) -> None:
    role = request.headers.get("x-auth-role", "viewer")
    if role != "admin":
        raise HTTPException(status_code=403, detail="admin role required")


_MAX_LIMIT = 1000


class AuditLogQuery(BaseModel):
    """Strict-schema query model. `extra='forbid'` rejects unknown keys
    with 422 before the handler runs (memory:pattern)."""

    model_config = ConfigDict(extra="forbid")

    actor_user_id: int | None = None
    action: str | None = None
    action_prefix: str | None = None
    target_type: str | None = None
    target_id: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    limit: int = Field(default=100, ge=0, le=_MAX_LIMIT)
    offset: int = Field(default=0, ge=0)
    format: Literal["json", "csv"] = "json"


def _row_dict(r: AuditLogRow) -> dict[str, Any]:
    d = asdict(r)
    # Datetime → ISO string; FastAPI handles this for JSON automatically
    # but CSV needs it explicit.
    d["at"] = r.at.isoformat() if r.at else None
    return d


_CSV_DANGER_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value: Any) -> str:
    """OWASP CSV-injection guard: prefix cells starting with a formula
    operator with a single apostrophe so Excel/Sheets render literally."""
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        s = _json.dumps(value, separators=(",", ":"), sort_keys=True)
    else:
        s = str(value)
    if s and s[0] in _CSV_DANGER_PREFIXES:
        return "'" + s
    return s


def _render_csv(rows: list[AuditLogRow]) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf, quoting=csv.QUOTE_ALL)
    writer.writerow(
        [
            "id",
            "actor_user_id",
            "action",
            "target_type",
            "target_id",
            "before_json",
            "after_json",
            "at",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                _csv_safe(r.id),
                _csv_safe(r.actor_user_id),
                _csv_safe(r.action),
                _csv_safe(r.target_type),
                _csv_safe(r.target_id),
                _csv_safe(r.before_json),
                _csv_safe(r.after_json),
                _csv_safe(r.at.isoformat() if r.at else None),
            ]
        )
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="audit-log.csv"',
        },
    )


def _coerce_query(params: dict[str, Any]) -> AuditLogQuery:
    try:
        return AuditLogQuery(**params)
    except Exception as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/api/audit-log")
def get_audit_log(request: Request) -> Any:
    _require_admin(request)
    raw = dict(request.query_params)
    q = _coerce_query(raw)

    store = get_audit_log_store()
    rows = store.query(
        actor_user_id=q.actor_user_id,
        action=q.action,
        action_prefix=q.action_prefix,
        target_type=q.target_type,
        target_id=q.target_id,
        since=q.since,
        until=q.until,
        limit=q.limit,
        offset=q.offset,
    )

    if q.format == "csv":
        return _render_csv(rows)

    total = store.count(
        actor_user_id=q.actor_user_id,
        action=q.action,
        action_prefix=q.action_prefix,
        target_type=q.target_type,
        target_id=q.target_id,
        since=q.since,
        until=q.until,
    )
    filters = {
        k: v
        for k, v in q.model_dump(exclude={"limit", "offset", "format"}).items()
        if v is not None
    }
    # Datetimes → ISO strings for JSON echo.
    for k, v in list(filters.items()):
        if isinstance(v, datetime):
            filters[k] = v.isoformat()
    return {
        "rows": [_row_dict(r) for r in rows],
        "total": total,
        "limit": q.limit,
        "offset": q.offset,
        "filters": filters,
    }
