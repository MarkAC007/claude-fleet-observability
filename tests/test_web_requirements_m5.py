"""M5 step 17 — Anti: web/requirements.txt is byte-for-byte unchanged from M4.

M5 introduces zero new top-level runtime pip deps. pyyaml is already
present (M4 added it for the redaction YAML renderer; the M5 skill_bundle
loader reuses it). hashlib/urllib/pathlib are stdlib — the reconcile
script ships with zero install footprint.
"""

from pathlib import Path

REQ = Path(__file__).resolve().parent.parent / "web" / "requirements.txt"

# Exact M4 contents. If a future milestone needs a new runtime dep this
# baseline updates with that milestone — M5 itself MUST NOT touch the file.
EXPECTED = """\
fastapi==0.115.6
uvicorn==0.32.1
python-multipart==0.0.20
starlette==0.41.3
httpx==0.28.1
authlib==1.3.2
itsdangerous==2.2.0
bcrypt==4.2.1
pyjwt[crypto]==2.10.1
cryptography==44.0.0
psycopg[binary]==3.2.3
pyyaml==6.0.2
"""


def test_requirements_byte_equal_to_m4_baseline():
    actual = REQ.read_text()
    assert actual == EXPECTED, (
        "M5 must NOT add a runtime pip dep. Reconcile script is stdlib-only; "
        "skill_bundle loader reuses M4's pyyaml. "
        f"Diff:\n{actual!r}\nvs\n{EXPECTED!r}"
    )


def test_pyyaml_present_for_skill_bundle_loader():
    """Sanity: pyyaml MUST stay because skill_bundle.py parses manifest.yaml."""
    assert "pyyaml" in REQ.read_text()
