"""M6 step 18 — cc-agent shiv build.

Smoke-tests the bin/cc-agent/build.sh contract via shiv's Python API (no
shell-out — works on every CI runner). Asserts:
- The built .pyz is a valid zip.
- It contains the cc_agent package and its deps (httpx, pydantic_core).
- `python <pyz> --version` exits 0.

The CI release workflow (.github/workflows/cc-agent-release.yml) runs the
equivalent shell build under matrix runners; the matrix step is asserted by
test_cc_agent_release_workflow.py.
"""

from __future__ import annotations

import subprocess
import sys
import zipfile
from pathlib import Path

import pytest


REPO = Path(__file__).resolve().parent.parent
AGENT_ROOT = REPO / "bin" / "cc-agent"


@pytest.fixture
def built_pyz(tmp_path):
    pytest.importorskip("shiv")

    out = tmp_path / "cc-agent-test.pyz"
    # Build via shiv's CLI for fidelity with build.sh.
    r = subprocess.run(
        [
            sys.executable,
            "-m",
            "shiv",
            "-c",
            "cc-agent",
            "-o",
            str(out),
            "--reproducible",
            "-p",
            "/usr/bin/env python3",
            str(AGENT_ROOT),
        ],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr or r.stdout
    return out


def test_built_pyz_is_valid_zip(built_pyz):
    assert built_pyz.exists()
    assert zipfile.is_zipfile(built_pyz)


def test_built_pyz_contains_cc_agent_and_deps(built_pyz):
    with zipfile.ZipFile(built_pyz) as z:
        names = z.namelist()
        # cc_agent package present.
        assert any("cc_agent/__init__.py" in n for n in names), (
            "cc_agent package missing from bundle"
        )
        # httpx and pydantic bundled by shiv (top-level dirs in the _bootstrap/site-packages).
        assert any("/httpx/" in n or n.startswith("httpx/") for n in names), (
            "httpx missing from shiv bundle"
        )
        assert any("/pydantic/" in n or n.startswith("pydantic/") for n in names), (
            "pydantic missing from shiv bundle"
        )


def test_built_pyz_version_exit_zero(built_pyz):
    r = subprocess.run(
        [sys.executable, str(built_pyz), "--version"],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip()


def test_build_sh_exists_and_executable():
    bs = AGENT_ROOT / "build.sh"
    assert bs.exists()
    import os
    import stat

    mode = stat.S_IMODE(os.stat(bs).st_mode)
    assert mode & 0o100, f"build.sh must be user-executable, got {oct(mode)}"
