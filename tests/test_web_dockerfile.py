"""Web (M2) Dockerfile invariants: pinned FROM, glob COPY, exposes 8000."""

import re
from pathlib import Path

DOCKERFILE = Path(__file__).resolve().parent.parent / "web" / "Dockerfile"


def _text():
    return DOCKERFILE.read_text()


def test_from_is_pinned_python_3_12_slim():
    # Look for a FROM with a pinned tag/digest. python:3.12-slim with @sha256: is the pin.
    text = _text()
    m = re.search(r"^\s*FROM\s+python:3\.12-slim[@:][\w.\-:]+", text, re.MULTILINE)
    assert m, "web/Dockerfile must FROM python:3.12-slim pinned by digest or tag"
    assert "@sha256:" in m.group(0), (
        "web/Dockerfile must pin python:3.12-slim by digest (@sha256:...) — tag-only is unpinned"
    )


def test_uses_glob_copy_not_enumerated():
    text = _text()
    # Glob COPY for app source: `COPY cfo_web/*.py /app/cfo_web/`
    assert re.search(r"^\s*COPY\s+cfo_web/\*\.py\s+/app/cfo_web/", text, re.MULTILINE), (
        "web/Dockerfile must `COPY cfo_web/*.py /app/cfo_web/` (glob, not enumerated). "
        "Enumeration breaks when a new module lands — followup learning."
    )


def test_exposes_8000():
    assert re.search(r"^\s*EXPOSE\s+8000", _text(), re.MULTILINE), (
        "web/Dockerfile must EXPOSE 8000"
    )


def test_installs_requirements_before_app_copy():
    """Layer order matters for cache: deps before source."""
    text = _text()
    req_pos = text.find("requirements.txt")
    src_pos = text.find("cfo_web/*.py")
    assert req_pos != -1, "must reference requirements.txt"
    assert src_pos != -1, "must COPY cfo_web/*.py"
    assert req_pos < src_pos, "deps install must come before app COPY for cache reuse"
