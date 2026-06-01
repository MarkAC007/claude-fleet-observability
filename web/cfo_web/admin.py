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
from dataclasses import asdict

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict

from cfo_web.audit_log import get_audit_log_store
from cfo_web.cowork_config import render as render_cowork_config
from cfo_web.managed_settings import OS_PATHS, generate, render_install_script
from cfo_web.settings_store import (
    DEFAULT_OTLP_ENDPOINT,
    DEFAULT_OTLP_PROTOCOL,
    TelemetrySettings,
    get_redaction_rules_store,
    get_telemetry_settings_store,
)

_ALLOWED_PROTOCOLS = frozenset({"grpc", "http/json", "http/protobuf"})


class TelemetrySettingsIn(BaseModel):
    """Strict-schema input — `model_config(extra='forbid')` ensures no
    foreign keys (notably any raw-bodies toggle) sneak into the row."""

    model_config = ConfigDict(extra="forbid")

    log_user_prompts: bool = False
    log_tool_details: bool = False
    log_tool_content: bool = False
    otlp_endpoint: str = DEFAULT_OTLP_ENDPOINT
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


@router.get("/managed-settings/install-script")
def install_script(request: Request, os: str) -> Response:
    _require_admin(request)
    _validated_os(os)
    blob = generate(get_telemetry_settings_store().get())
    script = render_install_script(blob, os)
    filename = "install-managed-settings.ps1" if os == "windows" else "install-managed-settings.sh"
    return Response(
        content=script,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )
