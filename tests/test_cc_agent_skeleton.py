"""M6 step 12 — cc-agent package skeleton.

Asserts:
- bin/cc-agent/cc_agent/ is a proper Python package importable from sys.path.
- `cc-agent --version` and `cc-agent --help` exit 0.
- All six subcommands are listed in --help: connect, run, daemon, update,
  backfill, --check-self.
- OS-aware token-file path resolution returns the right path per OS.
- Anti: no file under cc_agent/ imports from cfo_web.*.
- Anti: pyproject.toml declares only the v1 dep set (httpx, pydantic, stdlib).
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest


REPO = Path(__file__).resolve().parent.parent
AGENT_PKG = REPO / "bin" / "cc-agent" / "cc_agent"
AGENT_ROOT = REPO / "bin" / "cc-agent"


def test_cc_agent_package_layout():
    assert AGENT_PKG.is_dir(), f"expected package dir at {AGENT_PKG}"
    assert (AGENT_PKG / "__init__.py").exists()
    assert (AGENT_PKG / "__main__.py").exists()
    assert (AGENT_PKG / "cli.py").exists()
    assert (AGENT_PKG / "config.py").exists()


def test_cc_agent_version_exit_zero():
    r = subprocess.run(
        [sys.executable, "-m", "cc_agent", "--version"],
        capture_output=True,
        text=True,
        cwd=str(AGENT_ROOT),
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip()


def test_cc_agent_help_lists_subcommands():
    r = subprocess.run(
        [sys.executable, "-m", "cc_agent", "--help"],
        capture_output=True,
        text=True,
        cwd=str(AGENT_ROOT),
    )
    assert r.returncode == 0, r.stderr
    out = r.stdout
    for sub in ("connect", "run", "daemon", "update", "backfill"):
        assert sub in out, f"subcommand {sub!r} missing from --help output"
    assert "--check-self" in out


def test_token_path_resolution_per_os(monkeypatch, tmp_path):
    from cc_agent.config import token_path_for

    home = tmp_path
    # Linux / macOS — XDG_CONFIG_HOME honoured.
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    p = token_path_for(system="Linux")
    assert p == home / ".config" / "cc-agent" / "token"
    p = token_path_for(system="Darwin")
    assert p == home / ".config" / "cc-agent" / "token"
    # Windows — APPDATA env.
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    p = token_path_for(system="Windows")
    assert p == tmp_path / "appdata" / "cc-agent" / "token"


def test_no_cfo_web_import_in_agent_pkg():
    """Anti: agent must not depend on the server package."""
    bad: list[tuple[Path, str]] = []
    for py in AGENT_PKG.rglob("*.py"):
        text = py.read_text()
        try:
            tree = ast.parse(text)
        except SyntaxError as e:
            bad.append((py, f"syntax error: {e}"))
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for n in node.names:
                    if n.name.startswith("cfo_web"):
                        bad.append((py, n.name))
            elif isinstance(node, ast.ImportFrom):
                if node.module and node.module.startswith("cfo_web"):
                    bad.append((py, node.module))
    assert not bad, f"cc_agent must not import cfo_web.*: {bad}"


def test_pyproject_declares_only_v1_deps():
    """Anti: only httpx + pydantic + stdlib in the agent dep set."""

    import tomllib

    pp = AGENT_ROOT / "pyproject.toml"
    assert pp.exists(), "bin/cc-agent/pyproject.toml missing"
    data = tomllib.loads(pp.read_text())
    deps = data.get("project", {}).get("dependencies", [])
    # Normalise to top-level package names (strip versions / extras).
    pkg_names = set()
    for d in deps:
        name = (
            d.split(";")[0]
            .split("[")[0]
            .split("==")[0]
            .split(">=")[0]
            .split("<=")[0]
            .split("~=")[0]
            .split(">")[0]
            .strip()
            .lower()
        )
        pkg_names.add(name)
    allowed = {"httpx", "pydantic"}
    bad = pkg_names - allowed
    assert not bad, f"cc-agent declares forbidden dep(s): {bad}"
    # Must declare entry-point.
    scripts = data.get("project", {}).get("scripts", {})
    assert scripts.get("cc-agent") == "cc_agent.cli:main", (
        "[project.scripts] cc-agent entry point missing or wrong"
    )
