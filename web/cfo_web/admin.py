"""M4 admin endpoints — /api/admin/* router.

All routes require role=admin via X-Auth-Role (injected by Caddy ForwardAuth
from the signed session cookie). Members and viewers get 403 — not 404 — so
the admin surface remains a visible class per DESIGN §5.

Endpoints land incrementally across M4 steps; the router is wired into
`cfo_web.app` once per step.
"""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException, Request

from cfo_web.settings_store import (
    TelemetrySettings,
    get_redaction_rules_store,
    get_telemetry_settings_store,
)


router = APIRouter(prefix="/api/admin")


def _require_admin(request: Request) -> None:
    role = request.headers.get("x-auth-role", "viewer")
    if role != "admin":
        raise HTTPException(status_code=403, detail="admin role required")


@router.get("/telemetry-settings")
def get_telemetry_settings(request: Request) -> dict:
    _require_admin(request)
    row = get_telemetry_settings_store().get()
    return asdict(row)
