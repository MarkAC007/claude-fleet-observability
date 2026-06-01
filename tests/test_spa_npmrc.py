"""SPA package's .npmrc must inherit host supply-chain lockdown.

Three settings are required:
  min-release-age=14    — block recently-published packages
  ignore-scripts=true   — postinstall scripts disabled
  allow-git=none        — no git:// or git+https:// installs
"""

from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "ui"
NPMRC = UI / ".npmrc"


def test_npmrc_exists():
    assert NPMRC.exists(), f"missing {NPMRC}"


def test_npmrc_min_release_age():
    text = NPMRC.read_text()
    assert any(
        line.strip().startswith("min-release-age=") for line in text.splitlines()
    ), text


def test_npmrc_ignore_scripts_true():
    text = NPMRC.read_text()
    assert "ignore-scripts=true" in text


def test_npmrc_allow_git_none():
    text = NPMRC.read_text()
    assert "allow-git=none" in text


def test_package_json_present_and_minimal():
    pj = UI / "package.json"
    assert pj.exists()
    import json

    data = json.loads(pj.read_text())
    deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
    required = {
        "react",
        "react-dom",
        "@tanstack/react-router",
        "@tanstack/react-query",
        "tailwindcss",
        "vite",
        "typescript",
        "@fontsource/inter",
        "@fontsource/jetbrains-mono",
    }
    missing = required - set(deps.keys())
    assert not missing, f"package.json missing deps: {missing}"
