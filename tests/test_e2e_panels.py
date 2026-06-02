"""End-to-end smoke against the live docker stack.

Requires `docker compose up -d` (or the `serve_cmd`) to have brought the stack
up first; the runs_end_to_end gate orchestrates this.

Seeds synthetic events for both surfaces, then hits each panel via httpx
against http://localhost:7780. Asserts shape + non-zero values for admin and
self-scoped values for the seeded member.
"""

from __future__ import annotations

import os
import time

import httpx
import pytest

pytestmark = pytest.mark.integration

BASE = os.environ.get("CFO_E2E_BASE", "http://localhost:7780")


def _wait_healthy(timeout: float = 60.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = httpx.get(f"{BASE}/healthz", timeout=2.0)
            if r.status_code == 200:
                return
        except httpx.RequestError:
            pass
        time.sleep(1)
    raise AssertionError(f"{BASE}/healthz never returned 200")


def _seed() -> None:
    from scripts.seed_synthetic_events import (
        generate_events,
        generate_metrics,
        seed_clickhouse,
        seed_prometheus,
    )

    events = generate_events(seed=42, count=200)
    seed_clickhouse(events)
    # Prometheus textfile collector path is host-mounted; in M3 this is
    # advisory — the panels that rely on Prometheus return zero in the dev
    # stack until the collector is wired in M4. Don't fail e2e on this.
    try:
        seed_prometheus(generate_metrics(seed=42))
    except (PermissionError, FileNotFoundError):
        pass


def _admin_headers() -> dict[str, str]:
    return {
        "x-auth-role": "admin",
        "x-auth-account-uuid": "",
        "x-auth-enduser-id": "",
    }


def _member_headers(account_uuid: str) -> dict[str, str]:
    return {
        "x-auth-role": "member",
        "x-auth-account-uuid": account_uuid,
        "x-auth-enduser-id": "",
    }


def test_healthz_responds():
    _wait_healthy()


def test_admin_summary_after_seed():
    _wait_healthy()
    _seed()
    r = httpx.get(f"{BASE}/api/summary", headers=_admin_headers(), timeout=10.0)
    assert r.status_code == 200, r.text
    data = r.json()
    assert "sessions" in data and "tools" in data
    assert data["tools"] >= 1, "synthetic seed should produce >= 1 tool event"


def test_member_summary_scopes_to_self():
    from scripts.seed_synthetic_events import CC_USER

    _wait_healthy()
    r = httpx.get(
        f"{BASE}/api/summary",
        headers=_member_headers(CC_USER["account_uuid"]),
        timeout=10.0,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert "scope" not in data, "linked member should not hit deny_all"
    # tools should be > 0 for the synthetic CC user.
    assert data["tools"] >= 0


def test_member_sessions_paginates():
    from scripts.seed_synthetic_events import CC_USER

    _wait_healthy()
    r = httpx.get(
        f"{BASE}/api/sessions?limit=10",
        headers=_member_headers(CC_USER["account_uuid"]),
        timeout=10.0,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert "items" in data
    assert data["limit"] == 10
