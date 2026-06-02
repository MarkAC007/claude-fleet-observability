"""Structural Antis for documentation + open-source repo prep.

One function per declared Anti (T3 plan default per memory:process /
memory:pattern). Every check is a file-existence, content-grep, YAML-parse,
or subprocess assertion — fires in <1s, no network.

Run: pytest tests/test_documentation_open_source_antis.py -q
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
DOCS = ROOT / "docs"
GH = ROOT / ".github"
WORKFLOWS = GH / "workflows"
SCREENSHOTS = DOCS / "screenshots"

NEW_WORKFLOWS = {
    "tests.yml",
    "lint.yml",
    "build-web.yml",
    "security.yml",
    "secret-scan.yml",
    "codeql.yml",
}


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


# --- Repo-config layer ---


def test_license_present() -> None:
    p = ROOT / "LICENSE"
    assert p.exists(), "LICENSE missing at repo root"
    text = _read(p)
    assert "MIT License" in text, "LICENSE must be MIT"
    assert "Mark Almeida-Cardy" in text, "LICENSE must name copyright holder"


def test_code_of_conduct_present() -> None:
    p = ROOT / "CODE_OF_CONDUCT.md"
    assert p.exists(), "CODE_OF_CONDUCT.md missing"
    text = _read(p)
    assert "Contributor Covenant" in text
    assert "2.1" in text


def test_security_root_present() -> None:
    p = ROOT / "SECURITY.md"
    assert p.exists(), "root SECURITY.md missing"
    text = _read(p)
    assert "Reporting" in text or "Disclosure" in text
    assert "@" in text, "must include a contact email"


def test_codeowners_present() -> None:
    p = GH / "CODEOWNERS"
    assert p.exists()
    assert "@MarkAC007" in _read(p)


def test_gitattributes_present() -> None:
    p = ROOT / ".gitattributes"
    assert p.exists()
    text = _read(p)
    assert "text=auto" in text
    assert "*.png" in text and "binary" in text


def test_issue_templates_present() -> None:
    assert (GH / "ISSUE_TEMPLATE" / "bug_report.md").exists()
    assert (GH / "ISSUE_TEMPLATE" / "feature_request.md").exists()


def test_pr_template_present() -> None:
    p = GH / "PULL_REQUEST_TEMPLATE.md"
    assert p.exists()
    text = _read(p).lower()
    assert "summary" in text
    assert "test plan" in text


def test_dependabot_present_and_weekly() -> None:
    p = GH / "dependabot.yml"
    assert p.exists()
    text = _read(p)
    assert "weekly" in text
    for ecosystem in ("pip", "npm", "docker", "github-actions"):
        assert ecosystem in text, f"dependabot missing ecosystem: {ecosystem}"


# --- Workflows layer (per-file existence; structural validation in test_workflows_valid.py) ---


def test_all_six_new_workflows_present() -> None:
    missing = [w for w in NEW_WORKFLOWS if not (WORKFLOWS / w).exists()]
    assert not missing, f"missing workflows: {missing}"


# --- Docs layer ---


def test_readme_no_design_stage_string() -> None:
    text = _read(README)
    assert "Design stage" not in text
    assert "design stage, no code yet" not in text


def test_readme_badge_row_present() -> None:
    text = _read(README)
    # Expect 6 CI workflow badges + license badge (≥7 badges total).
    badges = re.findall(r"\[!\[[^\]]+\]\([^)]+\)\]\([^)]+\)", text)
    assert len(badges) >= 6, f"README badge row has only {len(badges)} badges; want ≥6"


def test_readme_badge_workflow_files_exist() -> None:
    """Every workflow badge URL must point at a workflow file that exists."""
    text = _read(README)
    # GitHub workflow badges: …/actions/workflows/<file>/badge.svg
    refs = re.findall(r"/actions/workflows/([A-Za-z0-9_.-]+)/badge\.svg", text)
    assert refs, "no workflow badge URLs found in README"
    for fname in refs:
        assert (WORKFLOWS / fname).exists(), f"badge references missing workflow: {fname}"


def test_readme_has_default_creds_section_with_dev_only_warning() -> None:
    text = _read(README)
    assert "admin@local" in text
    assert "alice@example.com" in text
    # Must call out DEV-ONLY explicitly.
    assert re.search(r"DEV[- ]?ONLY|change before", text, re.IGNORECASE), \
        "README default-creds section must include a DEV-ONLY / change-before warning"


def test_readme_has_mermaid_architecture() -> None:
    text = _read(README)
    assert "```mermaid" in text, "README must include a mermaid architecture diagram"


def test_docs_contributing_present() -> None:
    p = DOCS / "CONTRIBUTING.md"
    assert p.exists()
    text = _read(p).lower()
    assert "pdca" in text or "rig" in text, "docs/CONTRIBUTING.md should cite the rig PDCA pattern"


def test_docs_security_present() -> None:
    p = DOCS / "SECURITY.md"
    assert p.exists()


def test_docs_architecture_present() -> None:
    p = DOCS / "ARCHITECTURE.md"
    assert p.exists()


def test_env_example_has_dev_only_warning() -> None:
    p = ROOT / ".env.example"
    text = _read(p)
    assert "CFO_BOOTSTRAP_ADMIN_EMAIL" in text
    assert "CFO_BOOTSTRAP_ADMIN_PASSWORD" in text
    # Warning must mention DEV ONLY (or DEV-ONLY) AND change-before-prod intent.
    assert re.search(r"DEV[- ]?ONLY", text), ".env.example must flag bootstrap defaults as DEV-ONLY"
    assert re.search(r"CHANGE.*PROD|change.*prod", text), \
        ".env.example must include a CHANGE-BEFORE-PROD note"


def test_user_doc_documents_default_creds() -> None:
    text = _read(DOCS / "USER.md")
    assert "admin@local" in text
    assert "alice@example.com" in text


# --- Screenshots ---


def test_screenshots_present() -> None:
    assert SCREENSHOTS.exists(), "docs/screenshots/ missing"
    pngs = list(SCREENSHOTS.glob("*.png"))
    assert pngs, "docs/screenshots/ has no PNGs"
    # Must include at least the login + dashboard captures.
    names = {p.name for p in pngs}
    assert "login.png" in names, "missing docs/screenshots/login.png"
    assert "dashboard.png" in names, "missing docs/screenshots/dashboard.png"


def test_screenshots_referenced_from_readme_and_docs() -> None:
    readme = _read(README)
    user_doc = _read(DOCS / "USER.md")
    admin_doc = _read(DOCS / "ADMIN.md")
    assert "docs/screenshots/login.png" in readme or "screenshots/login.png" in readme, \
        "README must reference docs/screenshots/login.png"
    assert "docs/screenshots/dashboard.png" in readme or "screenshots/dashboard.png" in readme, \
        "README must reference docs/screenshots/dashboard.png"
    # USER doc references user-facing screens; ADMIN doc references admin pages.
    assert "screenshots/" in user_doc, "docs/USER.md must reference docs/screenshots/"
    assert "screenshots/" in admin_doc, "docs/ADMIN.md must reference docs/screenshots/"


# --- Anti: no leaked default creds outside the allowlisted files ---

_DEFAULT_PASSWORD = "cfo-admin-dev"
_ALLOWED_DEFAULT_PASSWORD_FILES = {
    ".env.example",
    "README.md",
    "docs/USER.md",
    "docs/ADMIN.md",
    "docs/SECURITY.md",
    "install.sh",
    "scripts/capture_screenshots.py",
    "tests/test_documentation_open_source_antis.py",
    "tests/test_install_sh_refuses_default_password.py",
}


def test_default_password_only_in_allowlisted_files() -> None:
    cmd = [
        "git",
        "-C",
        str(ROOT),
        "grep",
        "-l",
        "--cached",
        _DEFAULT_PASSWORD,
    ]
    out = subprocess.run(cmd, capture_output=True, text=True)
    # git grep exits 1 on no matches — both 0 and 1 are valid here.
    assert out.returncode in (0, 1), out.stderr
    hits = {line.strip() for line in out.stdout.splitlines() if line.strip()}
    extras = hits - _ALLOWED_DEFAULT_PASSWORD_FILES
    # Allow the existing CFO test files that already reference the default in fixture env (none expected on main, but be safe).
    extras = {f for f in extras if not f.startswith("tests/test_e2e_")}
    assert not extras, f"default password leaks into unexpected files: {sorted(extras)}"


# --- Anti: no package.json/lockfile leak into repo root ---


def test_no_node_toolchain_at_repo_root() -> None:
    for fname in ("package.json", "pnpm-lock.yaml", "bun.lock"):
        assert not (ROOT / fname).exists(), f"unexpected {fname} at repo root"


# --- Anti: web/requirements.txt unchanged from main ---


def test_web_requirements_unchanged_from_main() -> None:
    target = ROOT / "web" / "requirements.txt"
    assert target.exists()
    proc = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "--exit-code", "origin/main", "--", "web/requirements.txt"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, (
        "web/requirements.txt changed from origin/main; docs project must not "
        "alter runtime deps. diff:\n" + proc.stdout
    )


# --- Anti: install.sh validate refuses the default bootstrap password ---


def test_install_sh_refuses_default_bootstrap_password() -> None:
    """Smoke: bash install.sh validate with default password must exit non-zero.

    Heavier subprocess test lives in test_install_sh_refuses_default_password.py;
    this is the Anti-aggregator's structural mirror.
    """
    install_sh = ROOT / "install.sh"
    text = _read(install_sh)
    # Structural: the literal default must appear AT LEAST once in install.sh as a guard string.
    assert _DEFAULT_PASSWORD in text, \
        "install.sh must reference the default password literal to refuse it"
    # And the refusal must mention 'default' so the operator-facing message is meaningful.
    assert re.search(r"default.*password|password.*default", text, re.IGNORECASE), \
        "install.sh must include a 'default password' diagnostic"


# --- Anti: repo visibility unchanged ---


def test_repo_visibility_is_private() -> None:
    if not os.environ.get("CFO_ANTI_CHECK_VISIBILITY", "1") == "1":
        pytest.skip("CFO_ANTI_CHECK_VISIBILITY=0 — visibility check skipped")
    proc = subprocess.run(
        [
            "gh",
            "repo",
            "view",
            "MarkAC007/claude-fleet-observability",
            "--json",
            "visibility",
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        pytest.skip(f"gh CLI unavailable: {proc.stderr.strip()}")
    data = json.loads(proc.stdout)
    assert data.get("visibility") == "PRIVATE", \
        f"repo visibility flipped to {data.get('visibility')!r} — must remain PRIVATE"
