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
    # M5: build context shifted to repo root, so COPY paths now have a
    # `web/` prefix. The glob discipline is unchanged.
    assert re.search(r"^\s*COPY\s+\S*cfo_web/\*\.py\s+/app/cfo_web/", text, re.MULTILINE), (
        "web/Dockerfile must `COPY <ctx>cfo_web/*.py /app/cfo_web/` (glob, not enumerated). "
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
    assert src_pos != -1, "must COPY <ctx>cfo_web/*.py"
    assert req_pos < src_pos, "deps install must come before app COPY for cache reuse"


# ------------------------------------------------------------------ M3 SPA stage


def test_has_multi_stage_with_node_builder():
    """M3 adds a Node 20 build stage that produces the SPA dist/."""
    text = _text()
    assert re.search(
        r"^\s*FROM\s+node:20[\w.\-:@]*\s+AS\s+ui-build", text, re.MULTILINE
    ), "web/Dockerfile must declare a Node 20 build stage named `ui-build`"


def test_spa_npmrc_copied_before_npm_ci():
    """Anti: npm ci must run after .npmrc is copied (supply-chain lockdown)."""
    text = _text()
    npmrc_pos = text.find(".npmrc")
    ci_pos = text.find("npm ci")
    assert npmrc_pos != -1, "Dockerfile must COPY the SPA .npmrc"
    assert ci_pos != -1, "Dockerfile must `npm ci` in the ui-build stage"
    assert npmrc_pos < ci_pos, ".npmrc must be COPY'd before `npm ci`"


def test_dockerfile_uses_npm_ci_not_install():
    """`npm install` is forbidden — lockfile-respecting ci is the rule."""
    text = _text()
    # Find any `npm install` lines that aren't a build command.
    bad_lines = [
        ln
        for ln in text.splitlines()
        if "npm install" in ln and "ci" not in ln
    ]
    assert not bad_lines, f"Dockerfile must use `npm ci`, not `npm install`: {bad_lines}"


def test_spa_dist_copied_from_ui_build_stage():
    text = _text()
    assert re.search(
        r"COPY\s+--from=ui-build\s+\S+\s+/app/cfo_web/static/dist/?",
        text,
    ), (
        "final stage must `COPY --from=ui-build ... /app/cfo_web/static/dist/` "
        "to ship the built SPA"
    )
