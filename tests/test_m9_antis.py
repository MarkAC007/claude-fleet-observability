"""M9 step 15 — consolidated regression suite for M9's load-bearing Antis.

Every assertion in this file maps to a line in plan.md's Definition of done.
The pattern lifts the M3+ AST/string-scan style ([memory:pattern]):
behaviour-free, ms-fast, run-on-every-commit.
"""

from __future__ import annotations

import ast
import hashlib
import re
import subprocess
from pathlib import Path

import pytest
import yaml


REPO_ROOT = Path(__file__).resolve().parent.parent


# ----------------------------- requirements.txt frozen --------------------


# Captured from the M8 tip via `git show rig/claude-fleet-observability-m8-...:web/requirements.txt`.
# Bumping this hash without a deliberate review is the bug this Anti catches.
_M8_REQUIREMENTS_MD5 = "6f8cdbf383aaeb0fedc1a5b66be40425"


def test_web_requirements_byte_identical_to_m8() -> None:
    actual = hashlib.md5((REPO_ROOT / "web" / "requirements.txt").read_bytes()).hexdigest()
    assert actual == _M8_REQUIREMENTS_MD5, (
        f"web/requirements.txt changed from M8 — runtime deps must stay "
        f"frozen at M8. Got md5={actual}, expected={_M8_REQUIREMENTS_MD5}."
    )


def test_playwright_not_in_runtime_requirements() -> None:
    body = (REPO_ROOT / "web" / "requirements.txt").read_text()
    for line in body.splitlines():
        head = line.strip().lower().split("==")[0]
        assert head != "playwright", (
            "playwright appeared in web/requirements.txt — must stay dev-only "
            "(requirements-dev.txt)."
        )


def test_playwright_in_dev_requirements() -> None:
    body = (REPO_ROOT / "requirements-dev.txt").read_text()
    assert re.search(r"(?m)^playwright==", body), (
        "playwright pin missing from requirements-dev.txt"
    )


# ----------------------------- compose.yaml shape -------------------------


def test_base_compose_excludes_grafana_and_tempo() -> None:
    parsed = yaml.safe_load((REPO_ROOT / "compose.yaml").read_text())
    services = parsed.get("services") or {}
    for forbidden in ("grafana", "tempo"):
        assert forbidden not in services, (
            f"compose.yaml must NOT define service {forbidden!r} — it belongs "
            "to install.sh-generated profile overlays (see compose.with-*.yaml)."
        )


# ----------------------------- doctor.py ---------------------------------


_STDLIB_ALLOWLIST = frozenset(
    {
        "__future__",
        "argparse",
        "ast",
        "json",
        "os",
        "pathlib",
        "re",
        "shutil",
        "socket",
        "ssl",
        "subprocess",
        "sys",
        "textwrap",
        "time",
        "typing",
        "urllib",
        "urllib.error",
        "urllib.parse",
        "urllib.request",
    }
)


def test_doctor_imports_are_stdlib_only() -> None:
    """AST-anti pattern from [memory:pattern]: lock the import set against
    accidental third-party creep on a deliverable shipped via MDM/Ansible."""
    tree = ast.parse((REPO_ROOT / "doctor.py").read_text())
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.add(node.module.split(".")[0])
    forbidden = {name for name in imported if name not in _STDLIB_ALLOWLIST}
    assert not forbidden, (
        f"doctor.py imports non-allowlist modules: {sorted(forbidden)}"
    )


def test_doctor_is_executable_and_python_shebang() -> None:
    doctor = REPO_ROOT / "doctor.py"
    assert doctor.exists()
    first_line = doctor.read_text().splitlines()[0]
    assert first_line.startswith("#!/usr/bin/env python3"), first_line
    mode = doctor.stat().st_mode
    assert mode & 0o100, "doctor.py is not executable"


# ----------------------------- install.sh --------------------------------


def test_install_sh_uses_bash_shebang() -> None:
    install = REPO_ROOT / "install.sh"
    assert install.exists()
    first_line = install.read_text().splitlines()[0]
    assert first_line.startswith("#!/usr/bin/env bash"), first_line


def test_install_sh_never_calls_sudo() -> None:
    body = (REPO_ROOT / "install.sh").read_text()
    # Whole-word match — embedded in `sudo-foo` would be a false positive.
    assert not re.search(r"(?m)^\s*sudo\b", body), (
        "install.sh must never require sudo — every step runs as the docker user."
    )


def test_install_sh_no_sed_inline_without_backup() -> None:
    """`sed -i` without an -i suffix is a GNU-only idiom that breaks macOS;
    the install.sh promise is portable POSIX bash, so the only acceptable
    pattern is `sed -i ''` (BSD) or `sed -i.bak` (portable).
    """
    body = (REPO_ROOT / "install.sh").read_text()
    for line in body.splitlines():
        # Strip comments
        bare = line.split("#", 1)[0]
        # Look for `sed -i` followed by space + a token that is not '' or
        # .<suffix>. Allow `sed -i.bak`, `sed -i ''`, `sed -i.backup`.
        m = re.search(r"\bsed\s+-i(\S*)\s+(\S+)", bare)
        if not m:
            continue
        suffix, next_arg = m.group(1), m.group(2)
        # OK if suffix is .<word> (portable) or next arg is '' (BSD form).
        if suffix.startswith(".") or next_arg in ("''", '""'):
            continue
        raise AssertionError(
            f"install.sh has a non-portable `sed -i` invocation: {line!r}"
        )


# ----------------------------- tests/e2e/ -----------------------------


def test_e2e_dir_exists_with_conftest() -> None:
    e2e = REPO_ROOT / "tests" / "e2e"
    assert e2e.is_dir(), "tests/e2e/ missing"
    assert (e2e / "conftest.py").exists(), "tests/e2e/conftest.py missing"
    assert (e2e / "__init__.py").exists(), "tests/e2e/__init__.py missing"


def test_e2e_dir_excluded_from_gitignored_screenshots() -> None:
    gitignore = (REPO_ROOT / ".gitignore").read_text()
    assert "tests/e2e/_screenshots/" in gitignore, (
        "tests/e2e/_screenshots/ must be gitignored — Playwright dumps PNGs there."
    )


# ----------------------------- docs -----------------------------


def test_admin_doc_mentions_luks_for_at_rest_encryption() -> None:
    body = (REPO_ROOT / "docs" / "ADMIN.md").read_text()
    assert "LUKS" in body
    assert "at-rest" in body.lower() or "at rest" in body.lower()


def test_user_doc_has_no_content_logging_instructions() -> None:
    body = (REPO_ROOT / "docs" / "USER.md").read_text()
    for forbidden in (
        "OTEL_LOG_USER_PROMPTS=1",
        "OTEL_LOG_TOOL_DETAILS=1",
        "OTEL_LOG_TOOL_CONTENT=1",
        "OTEL_LOG_RAW_API_BODIES",
    ):
        assert forbidden not in body, forbidden


# ----------------------------- profile overlay shape ---------------------


def test_install_overrides_emits_sha_or_version_pinned_images(tmp_path) -> None:
    """Anti: SHA-pinned images per the M2/M7 followup discipline. Tag-pin is
    acceptable; bare `:latest` is the bug this Anti catches."""
    import os

    env = {**os.environ, "CFO_OUTPUT_DIR": str(tmp_path)}
    subprocess.run(
        ["bash", str(REPO_ROOT / "install.sh"), "overrides", "with-grafana-and-tempo"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    for overlay in ("compose.with-grafana.yaml", "compose.with-tempo.yaml"):
        text = (tmp_path / overlay).read_text()
        assert ":latest" not in text, f"{overlay} contains :latest pin"
        # At least one `image:` line with a non-latest tag
        assert re.search(r"image:\s*[\w./-]+:[^\s]+", text), (
            f"{overlay} has no version-pinned image"
        )
