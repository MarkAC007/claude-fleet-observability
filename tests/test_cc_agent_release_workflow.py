"""M6 step 19 — release workflow YAML invariants.

The workflow at .github/workflows/cc-agent-release.yml:
- Triggers on tag pattern `cc-agent-v*`.
- Matrix covers all four release platforms (ubuntu-latest, macos-13, macos-14,
  windows-latest).
- Has `id-token: write` permission for keyless cosign OIDC.
- Calls `cosign verify-blob` after signing AND before `gh release upload`.

Anti: silent skip of cosign verify, or upload before verify (step ordering).
Anti: wrong tag pattern (e.g. `v*` instead of `cc-agent-v*`) — pollutes the
milestone-tag namespace.
"""

from __future__ import annotations

from pathlib import Path

import yaml


WF = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "cc-agent-release.yml"


def _load() -> dict:
    return yaml.safe_load(WF.read_text())


def test_workflow_file_exists():
    assert WF.exists(), "cc-agent release workflow missing"


def test_trigger_pattern_is_cc_agent_versioned():
    data = _load()
    # YAML's `on:` key parses to Python truthy `True` (bool); accept either.
    triggers = data.get("on") or data.get(True) or {}
    push = triggers.get("push") or {}
    tags = push.get("tags") or []
    assert tags == ["cc-agent-v*"], (
        f"trigger must be exactly cc-agent-v* (got {tags!r}) — keeps cc-agent "
        "versioning orthogonal to milestone tags"
    )


def test_id_token_write_permission():
    data = _load()
    perms = data.get("permissions") or {}
    assert perms.get("id-token") == "write", (
        "release workflow needs id-token: write for keyless cosign OIDC"
    )
    assert perms.get("contents") == "write", (
        "release workflow needs contents: write for gh release upload"
    )


def test_matrix_covers_four_platforms():
    data = _load()
    jobs = data.get("jobs", {})
    build_job = next((j for j in jobs.values() if "matrix" in (j.get("strategy") or {})), None)
    assert build_job, "no matrixed job in release workflow"
    matrix = build_job["strategy"]["matrix"]
    runs_on = matrix.get("os") or matrix.get("runs-on") or matrix.get("runs_on") or []
    needed = {"ubuntu-latest", "macos-13", "macos-14", "windows-latest"}
    assert set(runs_on) >= needed, f"matrix missing platforms: {needed - set(runs_on)}"


def test_cosign_verify_before_upload():
    """The self-verify step must run BEFORE the gh release upload step."""

    data = _load()
    jobs = data.get("jobs", {})
    for job_name, job in jobs.items():
        steps = job.get("steps", [])
        verify_idx = None
        upload_idx = None
        for idx, st in enumerate(steps):
            run = st.get("run") or ""
            uses = st.get("uses") or ""
            if "cosign verify-blob" in run:
                verify_idx = idx
            if "gh release upload" in run or "softprops/action-gh-release" in uses:
                upload_idx = idx
        if verify_idx is not None and upload_idx is not None:
            assert verify_idx < upload_idx, (
                f"In job {job_name!r}: cosign verify-blob must run before upload "
                f"(found verify at step {verify_idx}, upload at step {upload_idx})"
            )
            return
    raise AssertionError(
        "No job in release workflow has both `cosign verify-blob` and a release upload step"
    )


def test_cosign_sign_step_present():
    data = _load()
    text = WF.read_text()
    assert "cosign sign-blob" in text, (
        "release workflow must call cosign sign-blob"
    )
    assert "--yes" in text, "cosign sign-blob needs --yes (non-interactive)"
    assert "verify-blob" in text, "release workflow must include cosign verify-blob"
