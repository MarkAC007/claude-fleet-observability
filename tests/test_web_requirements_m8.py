"""M8 — Anti: web/requirements.txt is byte-identical to M7.

Locks the no-new-Python-runtime-dep invariant. Stdlib `csv` handles
CSV export; psycopg, FastAPI, Pydantic all already pinned at M2/M3.
"""

from __future__ import annotations

from pathlib import Path


M7_REQUIREMENTS = (
    "fastapi==0.115.6\n"
    "uvicorn==0.32.1\n"
    "python-multipart==0.0.20\n"
    "starlette==0.41.3\n"
    "httpx==0.28.1\n"
    "authlib==1.3.2\n"
    "itsdangerous==2.2.0\n"
    "bcrypt==4.2.1\n"
    "pyjwt[crypto]==2.10.1\n"
    "cryptography==44.0.0\n"
    "psycopg[binary]==3.2.3\n"
    "pyyaml==6.0.2\n"
)


def test_web_requirements_byte_identical_to_m7():
    path = Path(__file__).resolve().parent.parent / "web" / "requirements.txt"
    assert path.read_text() == M7_REQUIREMENTS, (
        "web/requirements.txt drifted from the M7 baseline — M8 must not "
        "add a new top-level Python runtime dep."
    )
