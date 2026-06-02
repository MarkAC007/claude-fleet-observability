"""Tempo traces read-API — M10. Gated by CFO_TRACES_ENABLED.

When the flag is unset or != "true", every route returns 404 (NOT 401/403)
so an unenabled cluster looks identical to a deploy without the routes —
no probing surface for misconfigured operators or curious clients.
"""

from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Query

from cfo_web.traces import query_slow_interactions


router = APIRouter(prefix="/api/traces", tags=["traces"])


def _traces_enabled() -> bool:
    """Read env at request time (not module import time) so test monkeypatch
    + lifespan re-reads work. Pattern matches the [memory:harness] fix for
    module-import-time env capture biting test isolation."""
    return os.environ.get("CFO_TRACES_ENABLED", "false").lower() == "true"


def _tempo_url() -> str:
    return os.environ.get("CFO_TEMPO_URL", "http://tempo:3200")


@router.get("/slow")
def slow(limit: int = Query(default=20, ge=1, le=200)) -> dict:
    if not _traces_enabled():
        raise HTTPException(status_code=404)
    rows = query_slow_interactions(_tempo_url(), limit=limit)
    return {"rows": rows}
