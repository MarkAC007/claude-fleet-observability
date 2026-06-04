"""M6 agent API router — `/api/agent/*` endpoints.

DESIGN §5 + §11:
- POST /api/agent/connect-code     — session-authed: mint an OTC for the user.
- POST /api/agent/claim            — public-with-OTC: exchange OTC for bearer.
- GET  /api/agent/tokens           — session-authed: list (admin: all, member: own).
- DELETE /api/agent/tokens/{id}    — session-authed: revoke (admin any, member own).
- GET  /api/agent/release          — bearer-authed (shared OR per-user).
- PUT  /api/agent/release          — session admin: update the singleton.

Auth model:
- Session endpoints read `X-Auth-Role` + `X-Auth-User-Id` headers injected by
  Caddy ForwardAuth (same pattern as M2-M5).
- The bearer endpoints (`release` GET) accept either the legacy shared
  `CFO_AGENT_TOKEN` env var OR a valid per-user `cc_agent_tokens.token_hash`
  match.

Every mutation (issue, claim, revoke, release update) writes an `audit_log`
row.
"""

from __future__ import annotations

import os
import secrets
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from cfo_web.agent_release_store import (
    ReleaseConfig,
    get_agent_release_store,
)
from cfo_web.agent_tokens import (
    AgentTokenError,
    get_agent_token_store,
)
from cfo_web.audit_log import get_audit_log_store


router = APIRouter(prefix="/api/agent")


DEFAULT_OTC_TTL_SECONDS = 600  # 10 minutes


def _otc_ttl_seconds() -> int:
    raw = os.environ.get("CFO_OTC_TTL_SECONDS")
    if raw is None:
        return DEFAULT_OTC_TTL_SECONDS
    try:
        return max(1, int(raw))
    except ValueError:
        return DEFAULT_OTC_TTL_SECONDS


def _actor_user_id(request: Request) -> Optional[int]:
    raw = request.headers.get("x-auth-user-id")
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _require_session_user(request: Request) -> int:
    uid = _actor_user_id(request)
    if uid is None:
        raise HTTPException(status_code=401, detail="authentication required")
    return uid


def _require_admin(request: Request) -> int:
    uid = _require_session_user(request)
    role = request.headers.get("x-auth-role", "viewer")
    if role != "admin":
        raise HTTPException(status_code=403, detail="admin role required")
    return uid


# ---------- request / response models ----------------------------------------


class _EmptyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClaimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., min_length=1)
    machine_id: str = Field(..., min_length=1)
    machine_name: Optional[str] = None


# ---------- /api/agent/connect-code ------------------------------------------


@router.post("/connect-code", status_code=201)
def connect_code(
    request: Request,
    _body: _EmptyBody = Body(default_factory=_EmptyBody),
) -> dict:
    uid = _require_session_user(request)
    ttl = _otc_ttl_seconds()
    store = get_agent_token_store()
    code = store.issue_claim_code(user_id=uid, ttl_seconds=ttl)

    expires = datetime.now(timezone.utc).timestamp() + ttl

    get_audit_log_store().append(
        actor_user_id=uid,
        action="agent_claim_code_issue",
        target_type="cc_agent_claim_codes",
        target_id=None,
        before_json=None,
        after_json={"ttl_seconds": ttl},
    )
    return {
        "code": code,
        "expires_at": datetime.fromtimestamp(expires, tz=timezone.utc).isoformat(),
        "ttl_seconds": ttl,
    }


# ---------- /api/agent/claim -------------------------------------------------


@router.post("/claim", status_code=201)
def claim(
    payload: ClaimRequest = Body(...),
) -> dict:
    store = get_agent_token_store()
    try:
        user_id, token = store.consume_claim_code(
            code=payload.code,
            machine_id=payload.machine_id,
            machine_name=payload.machine_name,
        )
    except AgentTokenError as exc:
        msg = str(exc).lower()
        if "unknown" in msg or "invalid" in msg:
            raise HTTPException(status_code=400, detail=str(exc))
        # expired / already-claimed: the resource is gone.
        raise HTTPException(status_code=410, detail=str(exc))

    # Audit row — carries only user_id, machine_id, machine_name, never the
    # plaintext token.
    get_audit_log_store().append(
        actor_user_id=user_id,
        action="agent_token_issue",
        target_type="cc_agent_tokens",
        target_id=None,
        before_json=None,
        after_json={
            "user_id": user_id,
            "machine_id": payload.machine_id,
            "machine_name": payload.machine_name,
        },
    )
    return {"token": token, "machine_id": payload.machine_id}


# ---------- /api/agent/tokens (GET, DELETE) ---------------------------------


def _token_row_to_dict(row) -> dict:
    return {
        "id": row.id,
        "user_id": row.user_id,
        "machine_id": row.machine_id,
        "machine_name": row.machine_name,
        "issued_at": row.issued_at.isoformat() if row.issued_at else None,
        "last_seen_at": row.last_seen_at.isoformat() if row.last_seen_at else None,
        "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None,
    }


@router.get("/tokens")
def list_tokens(request: Request, mine: int = 0) -> dict:
    uid = _require_session_user(request)
    role = request.headers.get("x-auth-role", "viewer")
    store = get_agent_token_store()
    if role == "admin" and not mine:
        rows = store.list_all()
    else:
        rows = store.list_for_user(user_id=uid)
    return {"tokens": [_token_row_to_dict(r) for r in rows]}


@router.delete("/tokens/{token_id}")
def revoke_token(request: Request, token_id: int) -> dict:
    uid = _require_session_user(request)
    role = request.headers.get("x-auth-role", "viewer")
    store = get_agent_token_store()
    # Find the row to check ownership.
    target = next((r for r in store.list_all() if r.id == token_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="token not found")
    if role != "admin" and target.user_id != uid:
        raise HTTPException(
            status_code=403, detail="cannot revoke another user's token"
        )

    already_revoked = target.revoked_at is not None
    store.revoke(token_id, actor_user_id=uid)
    if not already_revoked:
        get_audit_log_store().append(
            actor_user_id=uid,
            action="agent_token_revoke",
            target_type="cc_agent_tokens",
            target_id=str(token_id),
            before_json={"revoked_at": None},
            after_json={"revoked_at": "now"},
        )
    return {"id": token_id, "revoked": True}


# ---------- /api/agent/release (bearer GET, admin-session PUT) --------------


class ReleaseConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: Optional[str] = None
    current_version: Optional[str] = None
    min_compatible_version: Optional[str] = None
    release_url_template: Optional[str] = None


_PLATFORMS = (
    "linux_x86_64",
    "macos_arm64",
    "macos_x86_64",
    "windows_x86_64",
)


def _render_platforms(template: Optional[str], version: Optional[str]) -> dict:
    """Render the per-platform asset URLs.

    If `release_url_template` is set on the singleton, substitute `{version}`
    and `{platform}`; else fall back to the canonical GitHub release URL
    pattern for MarkAC007/claude-fleet-observability.
    """

    out: dict[str, dict] = {}
    fallback = (
        "https://github.com/MarkAC007/claude-fleet-observability/releases/"
        "download/cc-agent-v{version}/cc-agent-{platform}.pyz"
    )
    base = template or fallback
    sig = base + ".sig.bundle"
    for plat in _PLATFORMS:
        if version:
            url = base.replace("{version}", version).replace("{platform}", plat)
            sig_url = sig.replace("{version}", version).replace("{platform}", plat)
        else:
            url = None
            sig_url = None
        out[plat] = {"url": url, "signature_url": sig_url}
    return out


def _release_to_dict(cfg: ReleaseConfig) -> dict:
    return {
        "channel": cfg.channel,
        "current_version": cfg.current_version,
        "min_compatible_version": cfg.min_compatible_version,
        "release_url_template": cfg.release_url_template,
        "updated_at": cfg.updated_at.isoformat() if cfg.updated_at else None,
        "platforms": _render_platforms(cfg.release_url_template, cfg.current_version),
        "cosign_identity_regex": (
            r"^https://github\.com/MarkAC007/claude-fleet-observability/"
        ),
        "cosign_oidc_issuer": "https://token.actions.githubusercontent.com",
    }


def _check_agent_bearer(request: Request) -> None:
    """Accept either the legacy shared CFO_AGENT_TOKEN OR a valid per-user
    cc_agent_tokens row. Reject on missing / bad / revoked / machine-id mismatch."""
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="bearer token required")
    presented = auth[len("Bearer ") :]

    # GH #85 / CFO-02 minor: constant-time compare for parity with the
    # per-user path + bootstrap-code check. A network-timing oracle on a
    # bytewise `==` is impractical in practice, but it's a cheap fix.
    shared = os.environ.get("CFO_AGENT_TOKEN")
    if shared and secrets.compare_digest(presented, shared):
        return

    store = get_agent_token_store()
    row = store.lookup_token(presented)
    if row is None or row.revoked_at is not None:
        raise HTTPException(status_code=401, detail="invalid or revoked bearer")
    # Machine-id binding parity with /api/skills/manifest.
    presented_machine_id = request.headers.get("x-cc-agent-machine-id") or ""
    if presented_machine_id != row.machine_id:
        get_audit_log_store().append(
            actor_user_id=row.user_id,
            action="agent_token_machine_mismatch",
            target_type="cc_agent_tokens",
            target_id=str(row.id),
            before_json={"expected_machine_id": row.machine_id},
            after_json={"presented_machine_id": presented_machine_id or None},
        )
        raise HTTPException(status_code=401, detail="machine-id mismatch")
    store.mark_seen(row.id)


@router.get("/release")
def get_release(request: Request) -> dict:
    _check_agent_bearer(request)
    cfg = get_agent_release_store().get()
    return _release_to_dict(cfg)


@router.put("/release")
def put_release(
    request: Request,
    payload: ReleaseConfigUpdate = Body(...),
) -> dict:
    uid = _require_admin(request)
    fields = {k: v for k, v in payload.model_dump().items() if v is not None}
    store = get_agent_release_store()
    before = _release_to_dict(store.get())
    cfg = store.update(actor_user_id=uid, **fields)
    after = _release_to_dict(cfg)
    get_audit_log_store().append(
        actor_user_id=uid,
        action="agent_release_config_update",
        target_type="agent_release_config",
        target_id="1",
        before_json=before,
        after_json=after,
    )
    return after
