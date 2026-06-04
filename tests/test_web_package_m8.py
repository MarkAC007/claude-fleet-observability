"""M8 — Anti: web/cfo_web/ui/package.json dependencies + devDependencies
key sets are identical to M7.

Versions may evolve via lockfile-bound bumps; what M8 must NOT do is add
a NEW top-level package (or remove one) — both shapes signal scope drift.
"""

from __future__ import annotations

import json
from pathlib import Path


M7_DEPS = {
    "@fontsource/inter",
    "@fontsource/jetbrains-mono",
    "@tanstack/react-query",
    "@tanstack/react-router",
    "react",
    "react-dom",
}

M7_DEV_DEPS = {
    "@types/react",
    "@types/react-dom",
    "@vitejs/plugin-react",
    "autoprefixer",
    "postcss",
    "tailwindcss",
    "typescript",
    "vite",
}


def _load_package():
    path = (
        Path(__file__).resolve().parent.parent
        / "web"
        / "cfo_web"
        / "ui"
        / "package.json"
    )
    return json.loads(path.read_text())


def test_dependencies_set_unchanged_from_m7():
    pkg = _load_package()
    assert set(pkg["dependencies"].keys()) == M7_DEPS


def test_devdependencies_set_unchanged_from_m7():
    pkg = _load_package()
    assert set(pkg["devDependencies"].keys()) == M7_DEV_DEPS
