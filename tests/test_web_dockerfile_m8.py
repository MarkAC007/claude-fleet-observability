"""M8 — Anti: Dockerfile uses glob COPY for web/cfo_web/*.py, not an
enumerated list (memory:followup — enumerated COPY breaks the moment a
new module is added; v2 of the debt-tracker hit this).

Also asserts the new M8 modules (audit_log_api.py, users_api.py) live
where the glob picks them up.
"""

from __future__ import annotations

import re
from pathlib import Path


WEB = Path(__file__).resolve().parent.parent / "web"
DOCKERFILE = WEB / "Dockerfile"


def test_dockerfile_uses_glob_for_cfo_web_py_files():
    src = DOCKERFILE.read_text()
    glob_pattern = re.compile(
        r"^COPY\s+web/cfo_web/\*\.py\s+/app/cfo_web/",
        re.MULTILINE,
    )
    assert glob_pattern.search(src), (
        "Dockerfile must `COPY web/cfo_web/*.py /app/cfo_web/` (glob), not "
        "an enumerated file list. Enumerated lists silently drop new modules."
    )


def test_dockerfile_no_enumerated_py_copy_for_cfo_web():
    """Enumerated copies of two-or-more .py files in the cfo_web layer
    are forbidden — they're the failure shape the followup catches."""
    src = DOCKERFILE.read_text()
    enumerated = re.compile(
        r"^COPY\s+web/cfo_web/\w+\.py\s+web/cfo_web/\w+\.py",
        re.MULTILINE,
    )
    assert not enumerated.search(src), "Dockerfile lists multiple .py files explicitly"


def test_new_m8_modules_under_cfo_web_root():
    """The Dockerfile's COPY glob is `web/cfo_web/*.py` — top-level only.
    Any new M8 module must live directly under web/cfo_web/, not in a
    sub-package."""
    for mod in ("audit_log_api.py", "users_api.py"):
        assert (WEB / "cfo_web" / mod).is_file(), (
            f"M8 module {mod} not at the glob's root — it would not be "
            f"copied into the final image."
        )
