"""M5 step 13 — Dockerfile must COPY the skill-bundle into the image.

Anti: no enumerated COPY of individual SKILL.md files — the directory COPY
scales by default (memory:followup, M2/M4 glob pattern).
"""

import re
from pathlib import Path

DOCKERFILE = Path(__file__).resolve().parent.parent / "web" / "Dockerfile"


def _text() -> str:
    return DOCKERFILE.read_text()


def test_dockerfile_copies_skill_bundle_directory():
    text = _text()
    # Match e.g. `COPY ../skill-bundle/ /app/skill-bundle/` since the
    # web/ build context root is at /home/mark/claude-fleet-observability/web.
    # Two possible shapes: dedicated build-context bind (COPY skill-bundle/)
    # or compose context shift. Either acceptable as long as /app/skill-bundle/
    # is targeted.
    assert re.search(
        r"COPY\s+.*skill-bundle/?\s+/app/skill-bundle/?",
        text,
    ), "Dockerfile must COPY skill-bundle/ to /app/skill-bundle/"


def test_dockerfile_no_enumerated_skill_md_copies():
    """Anti: never COPY individual SKILL.md files."""
    text = _text()
    bad = re.findall(r"COPY\s+\S+SKILL\.md\b", text)
    assert not bad, f"don't enumerate SKILL.md files in COPY: {bad}"


def test_dockerfile_keeps_glob_for_py_modules():
    """Regression: M4 used glob COPY *.py; M5 must preserve it (the path
    prefix shifted from cfo_web/ to web/cfo_web/ when the build context
    moved to the repo root)."""
    text = _text()
    assert re.search(r"COPY\s+\S*cfo_web/\*\.py", text), (
        "Dockerfile must keep glob COPY for cfo_web/*.py modules"
    )
