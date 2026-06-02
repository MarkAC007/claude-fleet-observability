"""M4 step 17 — web runtime dep set invariants.

The renderer + redaction.apply use `yaml.safe_dump` / `safe_load`, so
`pyyaml` must be in `web/requirements.txt` at runtime — not just in
`requirements-dev.txt`. Anti: no OTHER new top-level dep on top of M3's set.
"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RUNTIME_REQS = REPO / "web" / "requirements.txt"


def _parse(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        # Strip extras like `[binary]` and trailing comments.
        head = line.split("#", 1)[0].strip()
        name, sep, version = head.partition("==")
        if not sep:
            continue
        # Normalize extras: `pyjwt[crypto]==…` -> `pyjwt`.
        base = name.split("[", 1)[0].lower()
        out[base] = version
    return out


def test_pyyaml_pinned_in_runtime():
    pins = _parse(RUNTIME_REQS.read_text())
    assert "pyyaml" in pins, f"pyyaml must be in {RUNTIME_REQS}; got {sorted(pins)}"
    assert pins["pyyaml"] == "6.0.2", f"pyyaml must be pinned to 6.0.2; got {pins['pyyaml']}"


def test_no_unexpected_new_runtime_dep():
    """Anti — the runtime set may add `pyyaml` and nothing else over M3."""
    pins = _parse(RUNTIME_REQS.read_text())
    expected = {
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
        "pyyaml",  # M4 addition
    }
    actual = set(pins.keys())
    extra = actual - expected
    missing = expected - actual
    assert not extra, f"unexpected new runtime deps in M4: {extra}"
    assert not missing, f"expected runtime deps missing: {missing}"
