"""Step 14 — e2e integration tests parameterize BASE on CFO_PUBLIC_BASE_URL.

Hardcoded `BASE = "http://localhost:7780"` in M4/M2 e2e tests forces every
reverse-proxied install (Mark's `192.168.1.188:7780` already in .env) to
edit the test files before running them. Parameterize on the same env var
the deployment already uses.
"""

from __future__ import annotations

from pathlib import Path


TESTS = Path(__file__).resolve().parent
PARAMETERIZED = [
    TESTS / "test_e2e_admin_m4.py",
    TESTS / "test_e2e_oidc_login.py",
    TESTS / "test_e2e_install_bootstrap.py",
]


def test_e2e_files_reference_cfo_public_base_url() -> None:
    for path in PARAMETERIZED:
        body = path.read_text()
        assert "CFO_PUBLIC_BASE_URL" in body, (
            f"{path.name} must reference CFO_PUBLIC_BASE_URL via "
            f"os.environ.get(...) so reverse-proxied installs work."
        )


def test_e2e_files_have_no_hardcoded_localhost_base() -> None:
    for path in PARAMETERIZED:
        body = path.read_text()
        # Allow CFO_PUBLIC_BASE_URL default fallback (one localhost:7780 string),
        # but the BASE assignment must not be a bare hardcoded literal.
        bare = 'BASE = "http://localhost:7780"'
        assert bare not in body, (
            f"{path.name} still has `{bare}` — should be "
            f'`BASE = os.environ.get("CFO_PUBLIC_BASE_URL", "http://localhost:7780")`'
        )
