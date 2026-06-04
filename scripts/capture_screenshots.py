"""Capture dashboard screenshots for README + docs/.

Runs against the live stack at $CFO_PUBLIC_BASE_URL (default
http://192.168.1.188:7780). Logs in via the local-form path
(admin@local / cfo-admin-dev — DEV seed only), captures the main pages,
then logs out and logs back in via the mock-oidc SSO flow as
alice@example.com to demonstrate the SSO landing.

Save targets (idempotent — overwrites on each run):
    docs/screenshots/login.png
    docs/screenshots/dashboard.png
    docs/screenshots/admin-telemetry.png
    docs/screenshots/admin-audit-log.png
    docs/screenshots/admin-skills.png
    docs/screenshots/admin-users.png
    docs/screenshots/me-skills.png
    docs/screenshots/dashboard-sso.png

Usage:
    .venv-dev/bin/python scripts/capture_screenshots.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SCREENSHOTS = ROOT / "docs" / "screenshots"

BASE_URL = os.environ.get("CFO_PUBLIC_BASE_URL", "http://192.168.1.188:7780")
ADMIN_EMAIL = os.environ.get("CFO_BOOTSTRAP_ADMIN_EMAIL", "admin@local")
ADMIN_PASSWORD = os.environ.get("CFO_BOOTSTRAP_ADMIN_PASSWORD", "cfo-admin-dev")
SSO_EMAIL = os.environ.get("CFO_SSO_DEMO_EMAIL", "alice@example.com")

VIEWPORT = {"width": 1440, "height": 900}


def _snap(page: Page, name: str) -> None:
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    target = SCREENSHOTS / name
    page.screenshot(path=str(target), full_page=False)
    print(f"  wrote {target.relative_to(ROOT)}")


def _login_local(page: Page) -> None:
    page.goto(f"{BASE_URL}/auth/login", wait_until="networkidle")
    _snap(page, "login.png")
    # Local form login — selectors are intentionally permissive so a future
    # UI rename doesn't silently produce blank captures.
    email = page.locator("input[type='email'], input[name='email'], #email").first
    pw = page.locator("input[type='password'], input[name='password'], #password").first
    email.fill(ADMIN_EMAIL)
    pw.fill(ADMIN_PASSWORD)
    page.locator(
        "button[type='submit'], button:has-text('Sign in'), button:has-text('Log in')"
    ).first.click()
    page.wait_for_url(f"{BASE_URL}/**", timeout=15000)
    page.wait_for_load_state("networkidle")


def _login_sso(page: Page) -> None:
    page.goto(f"{BASE_URL}/auth/login", wait_until="networkidle")
    # Click the SSO button — different builds expose it as "Sign in with SSO",
    # "Continue with OIDC", or a provider name. Match any of them.
    sso_button = page.locator(
        "a:has-text('SSO'), button:has-text('SSO'), "
        "a:has-text('OIDC'), button:has-text('OIDC'), "
        "a:has-text('Continue with'), button:has-text('Continue with')"
    ).first
    sso_button.click()
    page.wait_for_load_state("networkidle")
    # The in-repo mock-oidc auto-grants the code without prompting, so the
    # browser lands directly on $BASE_URL/* without rendering a username
    # form. Production IdPs render a real form. Handle either path: if a
    # login input shows up within 2s, fill it; otherwise we're already
    # authenticated and the wait_for_url below will return immediately.
    try:
        page.wait_for_selector(
            "input[name='login'], input[name='username'], input[type='email']",
            timeout=2000,
        )
        page.fill(
            "input[name='login'], input[name='username'], input[type='email']",
            SSO_EMAIL,
        )
        page.locator("button[type='submit']").first.click()
    except Exception:
        # No prompt — mock-oidc / silent SSO. Continue to the wait below.
        pass
    page.wait_for_url(f"{BASE_URL}/**", timeout=15000)
    page.wait_for_load_state("networkidle")


def _capture_path(page: Page, path: str, name: str) -> None:
    page.goto(f"{BASE_URL}{path}", wait_until="networkidle")
    # Give the SPA a tick so async data lands before the snapshot.
    page.wait_for_timeout(750)
    _snap(page, name)


def main() -> int:
    if not SCREENSHOTS.parent.exists():
        SCREENSHOTS.parent.mkdir(parents=True, exist_ok=True)
    print(f"[capture] target = {BASE_URL}")
    print(f"[capture] output = {SCREENSHOTS.relative_to(ROOT)}/")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(viewport=VIEWPORT, ignore_https_errors=True)
            page = ctx.new_page()

            print("[capture] local-form login →", ADMIN_EMAIL)
            _login_local(page)
            _capture_path(page, "/", "dashboard.png")
            _capture_path(page, "/admin/telemetry", "admin-telemetry.png")
            _capture_path(page, "/admin/audit-log", "admin-audit-log.png")
            _capture_path(page, "/admin/skills", "admin-skills.png")
            _capture_path(page, "/admin/users", "admin-users.png")
            _capture_path(page, "/me/skills", "me-skills.png")

            # New context for SSO so cookies don't leak across.
            ctx.close()
            ctx = browser.new_context(viewport=VIEWPORT, ignore_https_errors=True)
            page = ctx.new_page()

            print("[capture] SSO login →", SSO_EMAIL)
            try:
                _login_sso(page)
                _capture_path(page, "/", "dashboard-sso.png")
            except Exception as exc:  # noqa: BLE001
                print(f"[capture] SSO capture skipped: {exc!r}")
        finally:
            browser.close()

    print("[capture] done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
