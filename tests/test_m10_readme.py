"""M10 step 11 — README documents the Tempo enable flow."""

from __future__ import annotations

from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
README = REPO_ROOT / "README.md"


def test_readme_documents_enable_flag() -> None:
    body = README.read_text()
    assert "CFO_TRACES_ENABLED=true" in body, (
        "README must show the operator the exact enable string"
    )


def test_readme_references_with_tempo_profile() -> None:
    body = README.read_text()
    assert "--profile with-tempo" in body, (
        "README must show the install.sh --profile with-tempo invocation"
    )


def test_readme_references_whats_slow_dashboard_path() -> None:
    body = README.read_text()
    assert "/dashboard/whats-slow" in body, (
        "README must point operators at the dashboard URL"
    )


def test_readme_warns_about_telemetry_beta_requirement() -> None:
    body = README.read_text()
    assert "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA" in body, (
        "README must mention the Claude Code client env var that emits spans "
        "(REFERENCES §1) — without it the panel is permanently empty"
    )
