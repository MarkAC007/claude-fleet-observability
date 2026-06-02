"""mock-oidc Dockerfile invariants: pinned FROM, glob COPY, exposes 8080."""

import re
from pathlib import Path

DOCKERFILE = Path(__file__).resolve().parent.parent / "mock-oidc" / "Dockerfile"


def _text():
    return DOCKERFILE.read_text()


def test_from_is_pinned_python_3_12_slim():
    text = _text()
    m = re.search(r"^\s*FROM\s+python:3\.12-slim[@:][\w.\-:]+", text, re.MULTILINE)
    assert m
    assert "@sha256:" in m.group(0)


def test_uses_glob_copy():
    assert re.search(
        r"^\s*COPY\s+mock_oidc/\*\.py\s+/app/mock_oidc/", _text(), re.MULTILINE
    )


def test_exposes_8080():
    assert re.search(r"^\s*EXPOSE\s+8080", _text(), re.MULTILINE)
