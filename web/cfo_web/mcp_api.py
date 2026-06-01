"""M5 MCP allowlist HTTP surface — /api/mcp/allowlist (DESIGN §11, §13).

Policy-only — there is no MCP traffic proxying here. Every mutation appends
an audit_log row (M4 pattern).
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import datetime

from fastapi import APIRouter, Body, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from cfo_web.audit_log import get_audit_log_store
from cfo_web.mcp_allowlist_store import (
    McpAllowlistEntry,
    get_mcp_allowlist_store,
)


router = APIRouter(prefix="/api/mcp")


def _require_admin(request: Request) -> None:
    role = request.headers.get("x-auth-role", "viewer")
    if role != "admin":
        raise HTTPException(status_code=403, detail="admin role required")


def _actor_user_id(request: Request) -> int | None:
    raw = request.headers.get("x-auth-user-id")
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _entry_to_dict(e: McpAllowlistEntry) -> dict:
    d = asdict(e) if is_dataclass(e) else dict(e.__dict__)
    for k, v in list(d.items()):
        if isinstance(v, datetime):
            d[k] = v.isoformat()
    return d


class AllowlistIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    server_name: str = Field(..., min_length=1)
    allowed: bool
    notes: str = ""


class AllowlistPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: bool


@router.get("/allowlist")
def list_allowlist(_request: Request) -> dict:
    return {"entries": [_entry_to_dict(e) for e in get_mcp_allowlist_store().list()]}


@router.post("/allowlist", status_code=201)
def create_entry(request: Request, payload: AllowlistIn = Body(...)) -> dict:
    _require_admin(request)
    actor = _actor_user_id(request)
    try:
        entry = get_mcp_allowlist_store().create(
            server_name=payload.server_name,
            allowed=payload.allowed,
            notes=payload.notes,
            added_by_user_id=actor,
        )
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    body = _entry_to_dict(entry)
    get_audit_log_store().append(
        actor_user_id=actor,
        action="mcp_allowlist.create",
        target_type="mcp_allowlist",
        target_id=str(entry.id),
        before_json=None,
        after_json=body,
    )
    return body


@router.patch("/allowlist/{entry_id}")
def patch_entry(
    request: Request,
    entry_id: int,
    payload: AllowlistPatch = Body(...),
) -> dict:
    _require_admin(request)
    store = get_mcp_allowlist_store()
    cur = store.get(entry_id)
    if cur is None:
        raise HTTPException(404, detail=f"mcp_allowlist id={entry_id} not found")
    actor = _actor_user_id(request)
    before = _entry_to_dict(cur)
    updated = store.set_allowed(entry_id, allowed=payload.allowed, actor_user_id=actor)
    after = _entry_to_dict(updated)
    get_audit_log_store().append(
        actor_user_id=actor,
        action="mcp_allowlist.set_allowed",
        target_type="mcp_allowlist",
        target_id=str(entry_id),
        before_json=before,
        after_json=after,
    )
    return after


@router.delete("/allowlist/{entry_id}", status_code=204)
def delete_entry(request: Request, entry_id: int) -> Response:
    _require_admin(request)
    store = get_mcp_allowlist_store()
    cur = store.get(entry_id)
    if cur is None:
        raise HTTPException(404, detail=f"mcp_allowlist id={entry_id} not found")
    actor = _actor_user_id(request)
    before = _entry_to_dict(cur)
    store.delete(entry_id)
    get_audit_log_store().append(
        actor_user_id=actor,
        action="mcp_allowlist.delete",
        target_type="mcp_allowlist",
        target_id=str(entry_id),
        before_json=before,
        after_json=None,
    )
    return Response(status_code=204)
