"""M8 — /api/users router. Admin-only.

`GET  /api/users`            — minimal user list for the SPA actor selector.
`PATCH /api/users/{id}/role` — change a user's role. Audited.

DESIGN §5: admin can "edit any user's role." The role enum is closed-set
(memory:pattern) via Pydantic `Literal[...]` + `extra='forbid'` so unknown
keys and unknown values 422 before the handler runs.

Anti-self-escalation: PATCH refuses with 400 when target_id == actor.
Even the last admin can't accidentally demote themselves; admin
relinquishment requires a different admin's action.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from cfo_web.audit_log import get_audit_log_store
from cfo_web.users import get_user_store


router = APIRouter()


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


class RoleChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["admin", "member", "viewer"]


def _row_to_dict(r) -> dict:
    d = asdict(r)
    # Don't leak the oidc_subject in admin listings — display_name + email
    # are enough; subject is a stable id, not a UI surface.
    d.pop("oidc_subject", None)
    return d


@router.get("/api/users")
def list_users(request: Request) -> dict:
    _require_admin(request)
    store = get_user_store()
    # `_rows.values()` is private; for the InMemoryUserStore it's a dict;
    # PgUserStore can implement list_all() later. For now this admin-only
    # list is bounded by the user count, which is small (≤500 per DESIGN
    # §12). Fall back to iterating ids when the store has a `_rows` attr.
    rows: list[dict] = []
    if hasattr(store, "_rows"):
        for row in store._rows.values():  # type: ignore[attr-defined]
            rows.append(_row_to_dict(row))
    rows.sort(key=lambda d: d["id"])
    return {"rows": rows[:500], "total": len(rows)}


@router.patch("/api/users/{user_id}/role")
def patch_user_role(
    user_id: int,
    request: Request,
    payload: RoleChange = Body(...),
) -> dict:
    _require_admin(request)
    actor = _actor_user_id(request)
    if actor is not None and actor == user_id:
        raise HTTPException(status_code=400, detail="cannot change your own role")

    store = get_user_store()
    target = store.get(user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="user not found")

    old_role = target.role
    new_role = payload.role
    if old_role == new_role:
        # No-op transition still audited so the action is visible.
        pass
    store.update_role(user_id, new_role)

    get_audit_log_store().append(
        actor_user_id=actor,
        action="users.role_change",
        target_type="user",
        target_id=str(user_id),
        before_json={"role": old_role},
        after_json={"role": new_role},
    )

    refreshed = store.get(user_id)
    return _row_to_dict(refreshed)
