"""M9 step 13 — docs/ADMIN.md structural Antis.

Locks the headers + compliance-default strings (DESIGN §9 / §15-#4) so
future doc edits cannot silently drop the SOC2/GDPR/LUKS notes.
"""

from __future__ import annotations

from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS = REPO_ROOT / "docs" / "ADMIN.md"


REQUIRED_HEADERS = (
    "# claude-fleet-observability — Admin guide",
    "## Prerequisites",
    "## Install",
    "## Run install.sh",
    "## At-rest encryption (LUKS)",
    "## SOC2 / GDPR defaults",
    "## Retention",
    "## Redaction (Cowork content-gating)",
    "## Audit log",
    "## Backup",
    "## Doctor",
    "## Roles & OIDC",
)


REQUIRED_STRINGS = (
    "LUKS",
    "90-day",
    "SOC2",
    "GDPR",
    "audit_log retention: forever",
    "OTEL_LOG_USER_PROMPTS=0 (default)",
)


def test_admin_doc_exists() -> None:
    assert DOCS.exists(), f"docs/ADMIN.md missing at {DOCS}"


@pytest.mark.parametrize("header", REQUIRED_HEADERS)
def test_admin_doc_has_required_header(header: str) -> None:
    body = DOCS.read_text()
    assert header in body, f"ADMIN.md missing header: {header!r}"


@pytest.mark.parametrize("substring", REQUIRED_STRINGS)
def test_admin_doc_contains_compliance_default(substring: str) -> None:
    body = DOCS.read_text()
    assert substring in body, f"ADMIN.md missing required string: {substring!r}"
