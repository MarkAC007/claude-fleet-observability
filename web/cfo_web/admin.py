"""M4 admin endpoints — /api/admin/* router.

All routes require role=admin via X-Auth-Role (injected by Caddy ForwardAuth
from the signed session cookie). Members and viewers get 403 — not 404 — so
the admin surface remains a visible class per DESIGN §5.

Endpoints land incrementally across M4 steps; the router is wired into
`cfo_web.app` once per step.
"""

from __future__ import annotations

import hashlib
import json
import os as _os
from dataclasses import asdict
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from cfo_web.audit_log import get_audit_log_store
from cfo_web.bootstrap_code_store import get_bootstrap_code_store
from cfo_web.brand import BrandRow, env_locked_keys, resolve_brand
from cfo_web.brand_store import get_brand_store
from cfo_web.cowork_config import render as render_cowork_config
from cfo_web.managed_settings import OS_PATHS, generate, render_install_script
from cfo_web.redaction_render import render as render_redaction_overlay
from cfo_web.settings_store import (
    ALLOWED_ACTIONS,
    ALLOWED_SURFACES,
    DEFAULT_OTLP_PROTOCOL,
    TelemetrySettings,
    _default_otlp_endpoint,
    get_redaction_rules_store,
    get_telemetry_settings_store,
)
from cfo_web.users import get_user_store


# In-process consumption is tracked by the BootstrapCodeStore latch
# (`is_consumed()`). Persistence across process restarts is enforced by the
# audit_log (`bootstrap_admin` row). Together they make the bootstrap
# surface one-shot per stack lifetime.

_ALLOWED_PROTOCOLS = frozenset({"grpc", "http/json", "http/protobuf"})


class RedactionRuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    surface: str = Field(..., min_length=1)
    action: str = Field(..., min_length=1)
    target_attr: str = Field(..., min_length=1)
    pattern: str | None = None


class TelemetrySettingsIn(BaseModel):
    """Strict-schema input — `model_config(extra='forbid')` ensures no
    foreign keys (notably any raw-bodies toggle) sneak into the row."""

    model_config = ConfigDict(extra="forbid")

    log_user_prompts: bool = False
    log_tool_details: bool = False
    log_tool_content: bool = False
    # Re-read env at request time so a partial PUT after an env change picks
    # up the current default instead of the module-import-frozen one (#34).
    otlp_endpoint: str = Field(default_factory=_default_otlp_endpoint)
    otlp_protocol: str = DEFAULT_OTLP_PROTOCOL
    otlp_headers: str = ""


router = APIRouter(prefix="/api/admin")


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


class BootstrapAdminIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3)
    one_time_code: str = Field(..., min_length=16, max_length=16)


def _first_run_gate() -> None:
    if _os.environ.get("CFO_FIRST_RUN") != "1":
        raise HTTPException(status_code=403, detail="first-run bootstrap disabled")


def _bootstrap_consumed_gate() -> None:
    """Refuse if any prior bootstrap_admin row exists, OR if the in-process
    BootstrapCodeStore latch has flipped. The first catches restarts; the
    second catches re-entry within the same process."""
    if get_bootstrap_code_store().is_consumed():
        raise HTTPException(
            status_code=403,
            detail="first-run bootstrap already consumed",
        )
    if get_audit_log_store().count(action="bootstrap_admin") > 0:
        raise HTTPException(
            status_code=403,
            detail="first-run bootstrap already consumed",
        )


@router.post("/bootstrap/init")
def bootstrap_init() -> dict:
    """Mint the one-time bootstrap code server-side.

    Replaces the broken `CFO_BOOTSTRAP_CODE` env-var flow (PR #21 finding #2).
    install.sh calls this first to learn the code, then POSTs it to
    /api/admin/bootstrap with the operator's email. The code is held in the
    process-local `BootstrapCodeStore` and never crosses a disk boundary —
    audit_log records the mint event but NOT the code itself.
    """
    _first_run_gate()
    _bootstrap_consumed_gate()
    store = get_bootstrap_code_store()
    try:
        code = store.mint()
    except RuntimeError as exc:
        # Distinguish "already minted, not yet consumed" from "already
        # consumed" so install.sh can give the operator a useful message.
        msg = str(exc)
        detail = (
            "first-run bootstrap code already minted"
            if "minted" in msg
            else "first-run bootstrap already consumed"
        )
        raise HTTPException(status_code=403, detail=detail) from exc

    get_audit_log_store().append(
        actor_user_id=None,
        action="bootstrap_init",
        target_type="bootstrap",
        target_id="0",
        before_json=None,
        after_json={"minted": True},
    )
    return {"one_time_code": code}


@router.post("/bootstrap")
def bootstrap_admin(payload: BootstrapAdminIn = Body(...)) -> dict:
    """First-run admin bootstrap.

    Gate: `CFO_FIRST_RUN=1` env var must be set AND `BootstrapCodeStore` must
    hold a not-yet-consumed mint matching the supplied code. Consumption is
    tracked both in the in-memory store (per-process) and in audit_log
    (persistent across restarts via PgAuditLogStore). To re-bootstrap,
    operators must reset audit_log (compliance-grade decision, not an
    env-var toggle).

    No `_require_admin` — the whole point is to mint the first admin.
    """
    _first_run_gate()
    _bootstrap_consumed_gate()

    if not get_bootstrap_code_store().consume(payload.one_time_code):
        raise HTTPException(status_code=403, detail="invalid bootstrap code")

    store = get_user_store()
    email = payload.email
    row = store.insert(
        oidc_subject=None,
        account_uuid=None,
        enduser_id=None,
        email=email,
        email_normalized=email.lower(),
        display_name=email,
        role="admin",
    )
    # Audit row: NEVER include the one_time_code in before_/after_json.
    get_audit_log_store().append(
        actor_user_id=None,
        action="bootstrap_admin",
        target_type="users",
        target_id=str(row.id),
        before_json=None,
        after_json={"email": email, "role": "admin", "user_id": row.id},
    )
    return {"email": email, "role": "admin", "user_id": row.id}


@router.get("/telemetry-settings")
def get_telemetry_settings(request: Request) -> dict:
    _require_admin(request)
    row = get_telemetry_settings_store().get()
    return asdict(row)


@router.put("/telemetry-settings")
def put_telemetry_settings(
    request: Request,
    payload: TelemetrySettingsIn = Body(...),
) -> dict:
    _require_admin(request)
    if payload.otlp_protocol not in _ALLOWED_PROTOCOLS:
        raise HTTPException(
            status_code=422,
            detail=f"otlp_protocol must be one of {sorted(_ALLOWED_PROTOCOLS)}",
        )

    store = get_telemetry_settings_store()
    before = store.get()
    new = TelemetrySettings(
        log_user_prompts=payload.log_user_prompts,
        log_tool_details=payload.log_tool_details,
        log_tool_content=payload.log_tool_content,
        otlp_endpoint=payload.otlp_endpoint,
        otlp_protocol=payload.otlp_protocol,
        otlp_headers=payload.otlp_headers,
    )
    actor = _actor_user_id(request)
    after = store.update(new, actor_user_id=actor)
    get_audit_log_store().append(
        actor_user_id=actor,
        action="telemetry_settings.update",
        target_type="telemetry_settings",
        target_id="1",
        before_json=asdict(before),
        after_json=asdict(after),
    )
    return asdict(after)


def _validated_os(os_param: str) -> str:
    if os_param not in OS_PATHS:
        raise HTTPException(
            status_code=400,
            detail=f"os must be one of {sorted(OS_PATHS)}",
        )
    return os_param


@router.get("/managed-settings/download")
def download_managed_settings(request: Request, os: str) -> Response:
    _require_admin(request)
    _validated_os(os)
    blob = generate(get_telemetry_settings_store().get())
    payload = json.dumps(blob, indent=2, sort_keys=True).encode("utf-8")
    return Response(
        content=payload,
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="managed-settings.json"',
        },
    )


@router.get("/cowork-config")
def cowork_config(request: Request) -> dict:
    _require_admin(request)
    return render_cowork_config(get_telemetry_settings_store().get())


def _rule_to_dict(rule) -> dict:
    return {
        "id": rule.id,
        "surface": rule.surface,
        "action": rule.action,
        "target_attr": rule.target_attr,
        "pattern": rule.pattern,
        "active": rule.active,
        "created_by_user_id": rule.created_by_user_id,
    }


@router.get("/redaction/rules")
def list_redaction_rules(request: Request) -> dict:
    _require_admin(request)
    rules = get_redaction_rules_store().list_active()
    return {"rules": [_rule_to_dict(r) for r in rules]}


@router.post("/redaction/rules", status_code=201)
def create_redaction_rule(
    request: Request,
    payload: RedactionRuleIn = Body(...),
) -> dict:
    _require_admin(request)
    if payload.surface not in ALLOWED_SURFACES:
        raise HTTPException(
            422, detail=f"surface must be one of {sorted(ALLOWED_SURFACES)}"
        )
    if payload.action not in ALLOWED_ACTIONS:
        raise HTTPException(
            422, detail=f"action must be one of {sorted(ALLOWED_ACTIONS)}"
        )

    actor = _actor_user_id(request)
    rule = get_redaction_rules_store().create(
        surface=payload.surface,
        action=payload.action,
        target_attr=payload.target_attr,
        pattern=payload.pattern,
        created_by_user_id=actor,
    )
    body = _rule_to_dict(rule)
    get_audit_log_store().append(
        actor_user_id=actor,
        action="redaction_rules.create",
        target_type="redaction_rules",
        target_id=str(rule.id),
        before_json=None,
        after_json=body,
    )
    return body


_DEFAULT_OVERLAY_PATH = Path("/etc/otelcol/redaction-overlay.yaml")


def _overlay_path() -> Path:
    override = _os.environ.get("CFO_REDACTION_OVERLAY_PATH")
    if override:
        return Path(override)
    return _DEFAULT_OVERLAY_PATH


@router.get("/redaction/preview")
def redaction_preview(request: Request) -> Response:
    _require_admin(request)
    rules = get_redaction_rules_store().list_active()
    text = render_redaction_overlay(rules)
    return Response(content=text, media_type="application/yaml")


@router.post("/redaction/apply")
def redaction_apply(request: Request) -> dict:
    _require_admin(request)
    rules = get_redaction_rules_store().list_active()
    text = render_redaction_overlay(rules)
    sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()

    path = _overlay_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)

    actor = _actor_user_id(request)
    payload = {"sha256": sha256, "pending_restart": True, "path": str(path)}
    get_audit_log_store().append(
        actor_user_id=actor,
        action="redaction.apply",
        target_type="otel_collector_overlay",
        target_id=str(path),
        before_json=None,
        after_json=payload,
    )
    return payload


@router.delete("/redaction/rules/{rule_id}", status_code=204)
def delete_redaction_rule(request: Request, rule_id: int) -> Response:
    _require_admin(request)
    store = get_redaction_rules_store()
    before = store.get(rule_id)
    if before is None:
        raise HTTPException(404, detail=f"redaction_rule id={rule_id} not found")
    actor = _actor_user_id(request)
    after = store.deactivate(rule_id, actor_user_id=actor)
    get_audit_log_store().append(
        actor_user_id=actor,
        action="redaction_rules.delete",
        target_type="redaction_rules",
        target_id=str(rule_id),
        before_json=_rule_to_dict(before),
        after_json=_rule_to_dict(after),
    )
    return Response(status_code=204)


@router.get("/managed-settings.json")
def managed_settings_json(request: Request) -> Response:
    """cc-agent reconciler endpoint — same JSON, ETag for cache validation."""
    _require_admin(request)
    blob = generate(get_telemetry_settings_store().get())
    payload = json.dumps(blob, indent=2, sort_keys=True).encode("utf-8")
    etag = '"' + hashlib.sha256(payload).hexdigest() + '"'
    return Response(
        content=payload,
        media_type="application/json",
        headers={"ETag": etag},
    )


class BrandIn(BaseModel):
    """PUT /api/admin/brand body. Strict-schema — `extra='forbid'` rejects
    any field the admin UI shouldn't be able to set (notably `assets_dir`,
    `tenant_id`, OIDC keys, etc.)."""

    model_config = ConfigDict(extra="forbid")

    org_name: str | None = None
    logo_url: str | None = None
    favicon_url: str | None = None
    primary_hex: str | None = None
    accent_hex: str | None = None
    custom_css: str | None = None


def _row_to_dict(row: BrandRow | None) -> dict | None:
    if row is None:
        return None
    return {
        "org_name": row.org_name,
        "logo_url": row.logo_url,
        "favicon_url": row.favicon_url,
        "primary_hex": row.primary_hex,
        "accent_hex": row.accent_hex,
        "custom_css": row.custom_css,
    }


@router.get("/brand")
def get_admin_brand(request: Request) -> dict:
    """Admin display surface. Returns the resolved brand + per-field
    `env_locked` map + filesystem paths the operator drops logo/favicon
    files at (DESIGN §15 #10: no upload UI; show paths)."""
    _require_admin(request)
    env = dict(_os.environ)
    row = get_brand_store().get()
    cfg = resolve_brand(env, row)
    return {
        "brand": {
            "org_name": cfg.org_name,
            "logo_url": cfg.logo_url,
            "favicon_url": cfg.favicon_url,
            "primary_hex": cfg.primary_hex,
            "accent_hex": cfg.accent_hex,
            "domain": cfg.domain,
            "login_tagline": cfg.login_tagline,
        },
        "env_locked": env_locked_keys(env),
        "assets_dir": cfg.assets_dir,
        "paths": {
            "logo": f"{cfg.assets_dir}/{Path(cfg.logo_url).name}",
            "favicon": f"{cfg.assets_dir}/{Path(cfg.favicon_url).name}",
        },
        "db_row": _row_to_dict(row),
    }


@router.put("/brand")
def put_admin_brand(request: Request, payload: BrandIn = Body(...)) -> dict:
    """Upsert the single-row brand override. Env values still win at resolve
    time — this is a per-field fallback for fields the operator did not
    pin at deploy. DESIGN §15 #10: no upload, only text/colour fields."""
    _require_admin(request)
    store = get_brand_store()
    before = _row_to_dict(store.get())
    new_row = BrandRow(
        org_name=payload.org_name,
        logo_url=payload.logo_url,
        favicon_url=payload.favicon_url,
        primary_hex=payload.primary_hex,
        accent_hex=payload.accent_hex,
        custom_css=payload.custom_css,
    )
    store.upsert(new_row)
    after = _row_to_dict(new_row)
    get_audit_log_store().append(
        actor_user_id=_actor_user_id(request),
        action="brand.update",
        target_type="brand",
        target_id="1",
        before_json=before,
        after_json=after,
    )
    return {"ok": True, "brand": after}


@router.get("/managed-settings/install-script")
def install_script(request: Request, os: str) -> Response:
    _require_admin(request)
    _validated_os(os)
    blob = generate(get_telemetry_settings_store().get())
    script = render_install_script(blob, os)
    filename = (
        "install-managed-settings.ps1"
        if os == "windows"
        else "install-managed-settings.sh"
    )
    return Response(
        content=script,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )
