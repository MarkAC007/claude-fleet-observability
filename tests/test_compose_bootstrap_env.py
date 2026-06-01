"""Step 2 — compose.yaml's web service env passes through CFO_FIRST_RUN.

The bootstrap one-time-code mint surface lives in the web container; the
container can only honour `CFO_FIRST_RUN=1` if compose.yaml propagates the
host env variable. This is a YAML-level assertion (no docker required) so
unit-suite catches the regression at TDD time, not at first install.
"""

from __future__ import annotations

from pathlib import Path

import yaml


REPO = Path(__file__).resolve().parent.parent
COMPOSE = REPO / "compose.yaml"


def test_compose_web_env_passes_through_first_run() -> None:
    data = yaml.safe_load(COMPOSE.read_text())
    web_env = data["services"]["web"]["environment"]
    assert "CFO_FIRST_RUN" in web_env, (
        "compose.yaml services.web.environment must declare CFO_FIRST_RUN — "
        "without it the bootstrap endpoint never sees the gate open."
    )
    # Must be a passthrough (defaults to empty so non-bootstrap installs are
    # unaffected); never hardcoded to "1" — that would leave the install
    # surface open in steady-state.
    val = web_env["CFO_FIRST_RUN"]
    assert val == "${CFO_FIRST_RUN:-}", (
        f"CFO_FIRST_RUN must be a host-env passthrough with empty default, "
        f"got {val!r}"
    )
