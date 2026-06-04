"""M5 skills router + bundle seeder + manifest endpoint.

API surface (DESIGN §11):
- /api/skills/registry        — admin CRUD + lifecycle transitions
- /api/skills/optin/{name}    — current-session user opt-in/out
- /api/skills/manifest        — bearer-auth reconciler endpoint
- /api/skills/content/...     — bearer-auth content streaming

Endpoints land incrementally; admin/lifecycle endpoints share the same
`_require_admin` / `_actor_user_id` helpers as the M4 admin router so the
audit_log pattern (before/after JSON) is identical.
"""

from __future__ import annotations

import os
import secrets
from dataclasses import asdict, is_dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from cfo_web.audit_log import get_audit_log_store
from cfo_web.skill_bundle import BundledSkill
from cfo_web.skills_store import (
    Skill,
    SkillsRegistryStore,
    get_optins_store,
    get_skills_store,
)
from cfo_web.users import UserRow, get_user_store


_ALLOWED_REQUIREMENT = frozenset({"mandatory", "recommended"})
_ALLOWED_STATUS_FILTER = frozenset(
    {"draft", "review", "approved", "rejected", "deprecated"}
)


def seed_bundle(
    store: SkillsRegistryStore,
    bundled: Iterable[BundledSkill],
) -> None:
    """Idempotent upsert of bundled skills into the registry.

    On first call (cold start): each bundled skill is inserted as
    `(source=bundled, status=approved, requirement=mandatory|recommended)`.
    On subsequent calls (container restart): only `manifest_json` and
    `description` refresh; lifecycle state (deprecation, custom approvers)
    is preserved by `upsert_bundled`.
    """
    for b in bundled:
        manifest_json = {
            "files": [
                {"path": f.path, "sha256": f.sha256, "size_bytes": f.size_bytes}
                for f in b.files
            ]
        }
        store.upsert_bundled(
            name=b.name,
            version=b.version,
            requirement=b.requirement,
            description=b.description,
            manifest_json=manifest_json,
        )


router = APIRouter(prefix="/api/skills")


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


def _role(request: Request) -> str:
    return request.headers.get("x-auth-role", "viewer")


def _skill_to_dict(s: Skill) -> dict:
    d = asdict(s) if is_dataclass(s) else dict(s.__dict__)
    # Serialise datetimes -> ISO strings; Path / set don't appear on Skill.
    for k, v in list(d.items()):
        if isinstance(v, datetime):
            d[k] = v.isoformat()
    return d


class DraftSkillIn(BaseModel):
    """POST body for creating a draft skill. `extra='forbid'` keeps cosign
    signatures (M6), client-supplied status / id, and any future M6 fields
    out of the M5 surface."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1)
    version: str = Field(..., min_length=1)
    requirement: str
    description: str = ""


@router.get("/registry")
def list_registry(request: Request, status: str | None = None) -> dict:
    role = _role(request)
    store = get_skills_store()
    rows: list[Skill]
    if role == "admin":
        if status is not None and status not in _ALLOWED_STATUS_FILTER:
            raise HTTPException(422, detail=f"unknown status {status!r}")
        rows = store.list(status=status)
    else:
        # Member / viewer: only `approved` rows visible; status query param
        # is honoured only when it's already 'approved' (anything else
        # silently narrows to nothing).
        if status not in (None, "approved"):
            rows = []
        else:
            rows = store.list(status="approved")
    return {"skills": [_skill_to_dict(r) for r in rows]}


@router.post("/registry", status_code=201)
def create_draft(
    request: Request,
    payload: DraftSkillIn = Body(...),
) -> dict:
    _require_admin(request)
    if payload.requirement not in _ALLOWED_REQUIREMENT:
        raise HTTPException(
            422,
            detail=f"requirement must be one of {sorted(_ALLOWED_REQUIREMENT)}",
        )
    actor = _actor_user_id(request)
    skill = get_skills_store().create_draft(
        name=payload.name,
        version=payload.version,
        requirement=payload.requirement,
        owner_user_id=actor,
        description=payload.description,
        manifest_json={"files": []},
    )
    body = _skill_to_dict(skill)
    get_audit_log_store().append(
        actor_user_id=actor,
        action="skills_registry.create_draft",
        target_type="skills_registry",
        target_id=str(skill.id),
        before_json=None,
        after_json=body,
    )
    return body


class RejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., min_length=1)


def _transition(
    request: Request,
    skill_id: int,
    action: str,
    *,
    require_body_reason: bool = False,
    reject_body: RejectIn | None = None,
) -> dict:
    _require_admin(request)
    store = get_skills_store()
    cur = store.get(skill_id)
    if cur is None:
        raise HTTPException(404, detail=f"skill id={skill_id} not found")
    before = _skill_to_dict(cur)
    actor = _actor_user_id(request)
    try:
        if action == "submit":
            new = store.submit(skill_id, actor_user_id=actor)
        elif action == "approve":
            new = store.approve(skill_id, actor_user_id=actor)
        elif action == "reject":
            assert reject_body is not None
            new = store.reject(skill_id, actor_user_id=actor, reason=reject_body.reason)
        elif action == "revise":
            new = store.revise(skill_id, actor_user_id=actor)
        elif action == "deprecate":
            new = store.deprecate(skill_id, actor_user_id=actor)
        else:
            raise HTTPException(404, detail=f"unknown transition {action}")
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    after = _skill_to_dict(new)
    get_audit_log_store().append(
        actor_user_id=actor,
        action=f"skills_registry.{action}",
        target_type="skills_registry",
        target_id=str(skill_id),
        before_json=before,
        after_json=after,
    )
    return after


@router.post("/registry/{skill_id}/submit")
def submit_skill(request: Request, skill_id: int) -> dict:
    return _transition(request, skill_id, "submit")


@router.post("/registry/{skill_id}/approve")
def approve_skill(request: Request, skill_id: int) -> dict:
    return _transition(request, skill_id, "approve")


@router.post("/registry/{skill_id}/reject")
def reject_skill(
    request: Request,
    skill_id: int,
    payload: RejectIn = Body(...),
) -> dict:
    return _transition(request, skill_id, "reject", reject_body=payload)


@router.post("/registry/{skill_id}/revise")
def revise_skill(request: Request, skill_id: int) -> dict:
    return _transition(request, skill_id, "revise")


@router.post("/registry/{skill_id}/deprecate")
def deprecate_skill(request: Request, skill_id: int) -> dict:
    return _transition(request, skill_id, "deprecate")


# ---------- opt-ins -------------------------------------------------------


def _require_session_user(request: Request) -> int:
    uid = _actor_user_id(request)
    if uid is None:
        raise HTTPException(401, detail="session required")
    return uid


@router.get("/optin")
def list_optins(request: Request) -> dict:
    uid = _require_session_user(request)
    return {"opted_in": get_optins_store().list_for_user(uid)}


def _resolve_recommended_skill_or_409(name: str) -> Skill:
    store = get_skills_store()
    latest = store.latest_approved(name)
    if latest is None:
        # No approved version — could be that nothing exists at all (404)
        # or only draft/rejected/deprecated rows. Distinguish for clarity.
        existing = [s for s in store.list() if s.name == name]
        if not existing:
            raise HTTPException(404, detail=f"skill {name!r} not found")
        raise HTTPException(
            409,
            detail=f"skill {name!r} has no approved version available for opt-in",
        )
    if latest.requirement != "recommended":
        raise HTTPException(
            409,
            detail=f"skill {name!r} is mandatory; opt-in is automatic",
        )
    return latest


@router.post("/optin/{name}")
def optin(request: Request, name: str) -> dict:
    uid = _require_session_user(request)
    _resolve_recommended_skill_or_409(name)
    store = get_optins_store()
    store.optin(user_id=uid, skill_name=name)
    return {"opted_in": store.list_for_user(uid)}


@router.delete("/optin/{name}")
def optout(request: Request, name: str) -> dict:
    uid = _require_session_user(request)
    store = get_optins_store()
    store.optout(user_id=uid, skill_name=name)
    return {"opted_in": store.list_for_user(uid)}


# ---------- manifest + content (bearer-auth) -------------------------------


DEFAULT_GRACE_DAYS = 7


def _grace_days() -> int:
    raw = os.environ.get("CFO_SKILL_GRACE_DAYS")
    if raw is None:
        return DEFAULT_GRACE_DAYS
    try:
        return int(raw)
    except ValueError:
        return DEFAULT_GRACE_DAYS


def _require_agent_bearer(request: Request) -> dict:
    """Authenticate the agent bearer; returns auth context.

    Two paths:
      - Legacy shared `CFO_AGENT_TOKEN` (M5 admin script): returns
        {"kind": "shared", "user": None}.
      - Per-user `cc_agent_tokens` row (M6 daemon): returns
        {"kind": "user", "user": UserRow, "token_id": int}.
    """

    from cfo_web.agent_tokens import get_agent_token_store

    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(401, detail="bearer token required")
    presented = auth[len("Bearer ") :]

    # GH #85 / CFO-02 minor: same constant-time compare as agent_api.py.
    shared = os.environ.get("CFO_AGENT_TOKEN")
    if shared and secrets.compare_digest(presented, shared):
        return {"kind": "shared", "user": None, "token_id": None}

    store = get_agent_token_store()
    row = store.lookup_token(presented)
    if row is None or row.revoked_at is not None:
        raise HTTPException(401, detail="invalid agent token")
    # Machine-id binding: every per-user bearer call MUST carry
    # X-CC-Agent-Machine-Id matching the row's stored machine_id.
    presented_machine_id = request.headers.get("x-cc-agent-machine-id") or ""
    if presented_machine_id != row.machine_id:
        # Audit the mismatch so admins can spot a stolen-bearer attempt.
        from cfo_web.audit_log import get_audit_log_store

        get_audit_log_store().append(
            actor_user_id=row.user_id,
            action="agent_token_machine_mismatch",
            target_type="cc_agent_tokens",
            target_id=str(row.id),
            before_json={"expected_machine_id": row.machine_id},
            after_json={"presented_machine_id": presented_machine_id or None},
        )
        raise HTTPException(401, detail="machine-id mismatch")
    # Per-user bearer found — resolve the dashboard user.
    user_store = get_user_store()
    user = user_store.get(row.user_id)
    if user is None:
        raise HTTPException(401, detail="token user no longer exists")
    store.mark_seen(row.id)
    return {"kind": "user", "user": user, "token_id": row.id}


def _resolve_user_from_query(
    account_uuid: str | None,
    enduser_id: str | None,
) -> UserRow | None:
    if not account_uuid and not enduser_id:
        raise HTTPException(400, detail="provide account_uuid or enduser_id")
    if account_uuid and enduser_id:
        raise HTTPException(400, detail="exactly one of account_uuid / enduser_id")
    store = get_user_store()
    if account_uuid:
        return store.find_by_account_uuid(account_uuid)
    return store.find_by_enduser_id(enduser_id) if enduser_id else None


def _resolve_user_from_per_user_bearer(
    bearer_user: UserRow,
    account_uuid: str | None,
    enduser_id: str | None,
) -> UserRow:
    """Per-user bearer auth — identity comes from the token row, NOT the
    query params. Mismatching query params are rejected with 400 (no silent
    override, no scope-widening)."""

    if account_uuid is not None and account_uuid != (bearer_user.account_uuid or ""):
        raise HTTPException(
            400,
            detail="account_uuid query does not match the bearer's user",
        )
    if enduser_id is not None and enduser_id != (bearer_user.enduser_id or ""):
        raise HTTPException(
            400,
            detail="enduser_id query does not match the bearer's user",
        )
    return bearer_user


def _build_manifest_entry(
    skill: Skill,
    *,
    deprecated: bool,
) -> dict:
    files = []
    for f in skill.manifest_json.get("files", []) or []:
        path = f["path"]
        files.append(
            {
                "path": path,
                "sha256": f.get("sha256", ""),
                "size_bytes": f.get("size_bytes", 0),
                "url": f"/api/skills/content/{skill.name}/{skill.version}/{path}",
            }
        )
    return {
        "name": skill.name,
        "version": skill.version,
        "requirement": skill.requirement,
        "deprecated": deprecated,
        "files": files,
    }


def _is_past_grace(skill: Skill, grace_days: int) -> bool:
    if skill.deprecated_at is None:
        return False
    if grace_days <= 0:
        return True
    deadline = skill.deprecated_at + timedelta(days=grace_days)
    return datetime.now(timezone.utc) >= deadline


@router.get("/manifest")
def manifest(
    request: Request,
    account_uuid: str | None = None,
    enduser_id: str | None = None,
) -> dict:
    auth = _require_agent_bearer(request)
    if auth["kind"] == "user":
        user = _resolve_user_from_per_user_bearer(
            auth["user"],
            account_uuid,
            enduser_id,
        )
    else:
        user = _resolve_user_from_query(account_uuid, enduser_id)

    grace = _grace_days()
    store = get_skills_store()

    # Mandatory: every approved mandatory skill at latest version.
    mandatory_names: set[str] = set()
    for s in store.list(status="approved", requirement="mandatory"):
        mandatory_names.add(s.name)
    for s in store.list(status="deprecated", requirement="mandatory"):
        if not _is_past_grace(s, grace):
            mandatory_names.add(s.name)

    # Recommended: only those the resolved user has opted in to.
    opted_in_names: set[str] = set()
    if user is not None:
        opted_in_names = set(get_optins_store().list_for_user(user.id))

    out_entries: list[dict] = []
    seen: set[tuple[str, str]] = set()

    for name in sorted(mandatory_names | opted_in_names):
        candidates = [s for s in store.list() if s.name == name]
        # Pick best: latest approved; else latest deprecated still in grace.
        approved = [s for s in candidates if s.status == "approved"]
        if approved:
            pick = max(approved, key=lambda s: s.version)
            deprecated_flag = False
        else:
            in_grace = [
                s
                for s in candidates
                if s.status == "deprecated" and not _is_past_grace(s, grace)
            ]
            if not in_grace:
                continue
            pick = max(in_grace, key=lambda s: s.version)
            deprecated_flag = True
        key = (pick.name, pick.version)
        if key in seen:
            continue
        seen.add(key)
        # Recommended-only filter: a user must have opted in.
        if pick.requirement == "recommended" and pick.name not in opted_in_names:
            continue
        out_entries.append(_build_manifest_entry(pick, deprecated=deprecated_flag))

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "grace_days": grace,
        "skills": out_entries,
    }


def _bundle_root() -> Path:
    return Path(os.environ.get("CFO_SKILL_BUNDLE_ROOT", "/app/skill-bundle"))


@router.get("/content/{name}/{version}/{file_path:path}")
def content(
    request: Request,
    name: str,
    version: str,
    file_path: str,
) -> FileResponse:
    _require_agent_bearer(request)
    skill = get_skills_store().get_by_name_version(name, version)
    if skill is None:
        raise HTTPException(404, detail=f"unknown skill {name}@{version}")

    tier_dir = _bundle_root() / skill.requirement / skill.name
    candidate = (tier_dir / file_path).resolve()
    try:
        # Anti: reject any path that escapes the skill tier dir.
        candidate.relative_to(tier_dir.resolve())
    except ValueError as exc:
        raise HTTPException(400, detail="path traversal rejected") from exc
    if not candidate.exists() or not candidate.is_file():
        raise HTTPException(404, detail=f"file not found: {file_path}")
    return FileResponse(candidate, media_type="application/octet-stream")
