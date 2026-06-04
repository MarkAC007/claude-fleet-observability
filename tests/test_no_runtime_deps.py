"""Anti-case: the M1 repo must not introduce any runtime Python dependency.

This stack ships configs + SQL + a shell script. Runtime is Docker images only.
Test guards the contract by failing the build if pyproject.toml/setup.cfg start
listing runtime deps.
"""

from pathlib import Path

import pytest
import tomllib

REPO = Path(__file__).resolve().parent.parent


def test_no_pyproject_runtime_dependencies():
    pyproject = REPO / "pyproject.toml"
    if not pyproject.exists():
        pytest.skip("no pyproject.toml — no runtime deps to leak")
    data = tomllib.loads(pyproject.read_text())
    project = data.get("project", {})
    deps = project.get("dependencies", [])
    assert not deps, f"M1 must not list runtime dependencies; pyproject has: {deps}"


def test_no_setup_cfg_install_requires():
    setup_cfg = REPO / "setup.cfg"
    if not setup_cfg.exists():
        pytest.skip("no setup.cfg")
    text = setup_cfg.read_text()
    assert "install_requires" not in text or "install_requires =\n" in text, (
        "M1 must not list runtime install_requires"
    )


def test_no_requirements_txt_runtime_deps():
    req = REPO / "requirements.txt"
    if not req.exists():
        pytest.skip("no requirements.txt — fine")
    # If a requirements.txt is added later, it must be empty or only comments.
    lines = [
        ln.strip()
        for ln in req.read_text().splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    assert not lines, f"requirements.txt must stay empty for M1; got: {lines}"
