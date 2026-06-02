"""M9 step 8 — Playwright smoke. /healthz returns 200 through chromium.

Uses the session-scoped admin_session BrowserContext so the suite runs
one Playwright loop. /healthz is unauthenticated, so the same context
that holds an admin cookie also exercises the public probe.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e


def test_healthz_returns_200(admin_session, live_url: str) -> None:
    page = admin_session.new_page()
    try:
        resp = page.goto(f"{live_url}/healthz")
        assert resp is not None
        assert resp.status == 200
    finally:
        page.close()
