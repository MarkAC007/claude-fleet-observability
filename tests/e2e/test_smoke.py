"""M9 step 8 — Playwright smoke. /healthz returns 'ok'."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e


def test_healthz_via_playwright(live_url: str) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            resp = page.goto(f"{live_url}/healthz")
            assert resp is not None
            assert resp.status == 200
        finally:
            browser.close()
