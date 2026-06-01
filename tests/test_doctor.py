"""M9 step 1 — doctor.py: stdlib-only health-check script at repo root.

Unit-level Antis bind doctor.py's two load-bearing contracts:
  * single-file, stdlib-only (AST import-allowlist),
  * non-zero exit code when /healthz is unreachable.

The integration assertion that doctor.py exits 0 against the LIVE healthy
stack lives in tests/e2e/ once Playwright is wired (step 8+) — running
the live stack here would couple every unit run to docker.
"""

from __future__ import annotations

import ast
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
DOCTOR = REPO_ROOT / "doctor.py"


# Python 3.12 stdlib top-level module names that doctor.py is allowed to import.
# Pinned narrowly — every new import requires a deliberate test bump.
STDLIB_ALLOWLIST = frozenset(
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


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_doctor_script_exists_and_is_python() -> None:
    assert DOCTOR.exists(), "doctor.py must live at repo root"
    first_line = DOCTOR.read_text().splitlines()[0]
    assert first_line.startswith("#!/usr/bin/env python3"), (
        f"doctor.py needs a python3 shebang, got: {first_line!r}"
    )


def test_doctor_imports_are_stdlib_only() -> None:
    tree = ast.parse(DOCTOR.read_text())
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.add(node.module.split(".")[0])
    # Strip the dotted-suffix variants down to their root for the comparison
    forbidden = {
        name for name in imported if name not in STDLIB_ALLOWLIST
    }
    assert not forbidden, (
        f"doctor.py imports non-allowlist modules: {sorted(forbidden)}. "
        "If a new stdlib module is genuinely needed, expand "
        "STDLIB_ALLOWLIST in this test."
    )


def test_doctor_unreachable_healthz_exits_nonzero(tmp_path: Path) -> None:
    # Point CFO_HOST_HTTP_PORT at a guaranteed-closed port so the healthz
    # check FAILs. doctor.py is a CI signal — any FAIL must produce a
    # non-zero exit so downstream tooling can branch on it.
    port = _find_free_port()
    env = {**os.environ, "CFO_HOST_HTTP_PORT": str(port)}
    # Run with --skip-docker so the test does not depend on a running daemon;
    # the healthz failure alone must be enough to push the exit code positive.
    result = subprocess.run(
        [sys.executable, str(DOCTOR), "--skip-docker", "--skip-env"],
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO_ROOT,
        timeout=15,
    )
    assert result.returncode != 0, (
        f"doctor.py exited 0 with healthz unreachable on port {port}; "
        f"stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    # Must surface a clear FAIL in stdout — silent exit codes are useless.
    assert "FAIL" in result.stdout, (
        f"doctor.py exit was non-zero but no [FAIL] line printed; "
        f"stdout={result.stdout!r}"
    )


def test_doctor_help_exits_zero() -> None:
    result = subprocess.run(
        [sys.executable, str(DOCTOR), "--help"],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        timeout=10,
    )
    assert result.returncode == 0
    assert "doctor" in result.stdout.lower()
