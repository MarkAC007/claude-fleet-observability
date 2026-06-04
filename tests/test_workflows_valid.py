"""Structural invariants for every workflow under .github/workflows/.

Each test runs once over the full set of YAML files. Failures name the
offending file so a regression is one diff away from being identified.

Invariants:
    * top-level permissions: contents: read (per-job widening allowed)
    * concurrency.group references github.ref AND cancel-in-progress: true
    * every `uses:` step pins to @vN (major-version float)
    * no workflow uses on: pull_request_target (drive-by fork-PR vector)
    * secret-scan + tests do not declare contents: write at the top level
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"

WORKFLOW_FILES = sorted(WORKFLOWS.glob("*.yml"))

# Pre-existing release workflows ship artifacts and tag releases — they
# legitimately need `contents: write` and don't want concurrency
# cancellation mid-publish. Strict invariants apply to everything except
# this set.
RELEASE_WORKFLOWS = {"cc-agent-release.yml"}
STRICT_WORKFLOWS = [p for p in WORKFLOW_FILES if p.name not in RELEASE_WORKFLOWS]

# Accept @vN, @vN.N, @vN.N.N (major-float pins, recommended) and bare
# semver tags @N.N.N (the form Trivy and a few other vendors ship).
USES_PIN_RE = re.compile(r"@v?\d+(?:\.\d+){0,2}$")


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _all_uses(workflow: dict) -> list[str]:
    """Walk every step in every job and collect `uses:` strings."""
    seen: list[str] = []
    jobs = workflow.get("jobs") or {}
    for job in jobs.values():
        for step in job.get("steps") or []:
            uses = step.get("uses")
            if uses:
                seen.append(uses)
    return seen


def test_workflow_set_nonempty() -> None:
    assert WORKFLOW_FILES, "no workflow files under .github/workflows/"


@pytest.mark.parametrize("wf", STRICT_WORKFLOWS, ids=lambda p: p.name)
def test_top_level_minimum_permissions(wf: Path) -> None:
    data = _load(wf)
    perms = data.get("permissions")
    assert perms is not None, f"{wf.name}: missing top-level permissions block"
    # Either a string ("read-all" is acceptable) or a dict with contents: read.
    if isinstance(perms, str):
        assert perms == "read-all", f"{wf.name}: permissions string must be 'read-all'"
    else:
        assert (
            perms.get("contents") == "read"
        ), f"{wf.name}: top-level permissions.contents must be 'read'"


@pytest.mark.parametrize("wf", STRICT_WORKFLOWS, ids=lambda p: p.name)
def test_concurrency_block(wf: Path) -> None:
    data = _load(wf)
    concur = data.get("concurrency")
    assert isinstance(concur, dict), f"{wf.name}: missing concurrency block"
    group = concur.get("group", "")
    assert (
        "github.ref" in group
    ), f"{wf.name}: concurrency.group must reference github.ref (got {group!r})"
    assert (
        concur.get("cancel-in-progress") is True
    ), f"{wf.name}: concurrency.cancel-in-progress must be true"


@pytest.mark.parametrize("wf", WORKFLOW_FILES, ids=lambda p: p.name)
def test_uses_pinned_to_major_version(wf: Path) -> None:
    data = _load(wf)
    uses = _all_uses(data)
    assert uses, f"{wf.name}: no uses: steps found"
    bad = [u for u in uses if not USES_PIN_RE.search(u)]
    assert not bad, f"{wf.name}: unpinned uses: {bad}"


@pytest.mark.parametrize("wf", WORKFLOW_FILES, ids=lambda p: p.name)
def test_no_pull_request_target(wf: Path) -> None:
    data = _load(wf)
    # PyYAML parses YAML key `on` as boolean True if unquoted at top level.
    trigger = data.get("on") if "on" in data else data.get(True)
    if isinstance(trigger, dict):
        assert (
            "pull_request_target" not in trigger
        ), f"{wf.name}: pull_request_target trigger forbidden"
    elif isinstance(trigger, list):
        assert (
            "pull_request_target" not in trigger
        ), f"{wf.name}: pull_request_target trigger forbidden"
    elif isinstance(trigger, str):
        assert (
            trigger != "pull_request_target"
        ), f"{wf.name}: pull_request_target trigger forbidden"


def test_secret_scan_and_tests_do_not_declare_contents_write() -> None:
    for name in ("secret-scan.yml", "tests.yml"):
        p = WORKFLOWS / name
        assert p.exists(), f"missing workflow: {name}"
        data = _load(p)
        perms = data.get("permissions") or {}
        if isinstance(perms, dict):
            assert (
                perms.get("contents") != "write"
            ), f"{name}: top-level contents: write forbidden"
