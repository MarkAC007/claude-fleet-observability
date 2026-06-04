"""M10 step 4 — `.env.example` declares the disabled-by-default traces flag."""

from __future__ import annotations

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
ENV_EXAMPLE = REPO_ROOT / ".env.example"


def test_cfo_traces_enabled_defaults_to_false() -> None:
    contents = ENV_EXAMPLE.read_text()
    assert "CFO_TRACES_ENABLED=false" in contents.splitlines(), (
        "DESIGN §15 #7 — .env.example must declare CFO_TRACES_ENABLED=false "
        "on its own line so operators opt in explicitly."
    )


def test_traces_flag_has_explanatory_comment_nearby() -> None:
    """The flag must be discoverable — DESIGN §15 #7 phrasing or a pointer
    to with-tempo profile within a few lines above the assignment."""
    lines = ENV_EXAMPLE.read_text().splitlines()
    idx = next(
        i for i, line in enumerate(lines) if line.strip() == "CFO_TRACES_ENABLED=false"
    )
    # Look at the 6 preceding lines for a comment that mentions either
    # "tempo" or "trace" (case-insensitive).
    context = "\n".join(lines[max(0, idx - 6) : idx]).lower()
    assert "tempo" in context or "trace" in context, (
        "CFO_TRACES_ENABLED must be preceded by an explanatory comment "
        "mentioning tempo/traces so operators understand its scope."
    )
