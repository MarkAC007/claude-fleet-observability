"""Runtime requirement-set name-allowlist anti.

Successor to the per-milestone byte-equality antis (M4/M5/M6/M8/M9.1/M10)
that gated each milestone's "no new top-level runtime dep" outcome. Those
byte locks blocked every Dependabot version bump from landing once the
milestones shipped; the value-add — "don't sneak a NEW package name into
runtime without review" — survives here as a package-name allowlist that
ignores pinned versions.

If a Dependabot bump touches versions only, this anti passes. If a PR adds
a brand-new package name, this anti trips and the operator either widens
the allowlist (with a note) or rejects the dep.
"""

from __future__ import annotations

from pathlib import Path


RUNTIME_REQS = Path(__file__).resolve().parent.parent / "web" / "requirements.txt"


# Top-level runtime packages permitted in web/requirements.txt.
# Sourced from M4 + M9.1 (psycopg added in M2/M8 path). Update when a new
# runtime dep is legitimately added — keep this set tight.
ALLOWED_RUNTIME_PACKAGES = {
    "fastapi",
    "uvicorn",
    "python-multipart",
    "starlette",
    "httpx",
    "authlib",
    "itsdangerous",
    "bcrypt",
    "pyjwt",
    "cryptography",
    "psycopg",
    "pyyaml",
}


def _parse(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        name, sep, version = line.partition("==")
        if not sep:
            continue
        out[name.split("[", 1)[0].lower()] = version
    return out


def test_runtime_dep_package_names_in_allowlist():
    pins = _parse(RUNTIME_REQS.read_text())
    actual = set(pins.keys())
    extra = actual - ALLOWED_RUNTIME_PACKAGES
    assert not extra, (
        f"web/requirements.txt added new top-level runtime package(s): {extra}. "
        f"If this is deliberate, add the names to ALLOWED_RUNTIME_PACKAGES with a "
        f"note about why the dep is needed at runtime (not requirements-dev)."
    )


def test_no_runtime_dep_missing_from_allowlist():
    """Catches the reverse drift: a package disappearing from
    requirements.txt without the allowlist being updated."""
    pins = _parse(RUNTIME_REQS.read_text())
    actual = set(pins.keys())
    missing = ALLOWED_RUNTIME_PACKAGES - actual
    assert not missing, (
        f"web/requirements.txt lost expected runtime package(s): {missing}. "
        f"If this is deliberate, prune ALLOWED_RUNTIME_PACKAGES."
    )
