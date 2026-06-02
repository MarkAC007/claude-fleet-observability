"""M9 step 14 — docs/USER.md structural Antis.

Locks the headers AND a set of anti-strings: the user guide MUST NOT
instruct enabling any content-logging toggle, ever. Those are admin-only
levers (DESIGN §9 / §15-#4) and the user guide that contradicts them
opens a real compliance gap.
"""

from __future__ import annotations

from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS = REPO_ROOT / "docs" / "USER.md"


REQUIRED_HEADERS = (
    "# claude-fleet-observability — User guide",
    "# Logging in",
    "# What you see",
    "# Connecting your machine (cc-agent)",
    "# Approved skills",
    "# Asking an admin to link your account",
)


FORBIDDEN_STRINGS = (
    # No instruction to flip content-logging toggles on (admin-only knobs).
    "OTEL_LOG_USER_PROMPTS=1",
    "OTEL_LOG_TOOL_DETAILS=1",
    "OTEL_LOG_TOOL_CONTENT=1",
    "OTEL_LOG_RAW_API_BODIES",
)


def test_user_doc_exists() -> None:
    assert DOCS.exists(), f"docs/USER.md missing at {DOCS}"


@pytest.mark.parametrize("header", REQUIRED_HEADERS)
def test_user_doc_has_required_header(header: str) -> None:
    body = DOCS.read_text()
    assert header in body, f"USER.md missing header: {header!r}"


@pytest.mark.parametrize("substring", FORBIDDEN_STRINGS)
def test_user_doc_does_not_instruct_content_logging(substring: str) -> None:
    body = DOCS.read_text()
    assert substring not in body, (
        f"USER.md contains forbidden content-logging instruction: {substring!r}. "
        "Those toggles are admin-only; the user guide must not instruct enabling them."
    )
