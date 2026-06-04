"""M5 step 4 — skill bundle loader (reads skill-bundle/manifest.yaml,
walks mandatory/ + recommended/, computes per-file SHA-256).

The loader is pure: takes a Path, returns a list of `BundledSkill`
dataclasses. The lifespan seeder consumes the output (next step).
"""

import hashlib
from pathlib import Path

import pytest

from cfo_web.skill_bundle import BundledSkill, BundledFile, load_bundle


def _write(p: Path, content: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)


def _make_bundle(root: Path):
    _write(
        root / "manifest.yaml",
        """\
skills:
  - name: security-review
    version: 1.0.0
    requirement: mandatory
    description: Review the current diff for security regressions.
  - name: pr-template
    version: 0.2.0
    requirement: recommended
    description: Apply a standard PR description template.
""",
    )
    _write(
        root / "mandatory" / "security-review" / "SKILL.md",
        "# security-review SKILL.md\n",
    )
    _write(
        root / "mandatory" / "security-review" / "helper.sh", "#!/bin/bash\necho hi\n"
    )
    _write(
        root / "recommended" / "pr-template" / "SKILL.md", "# pr-template SKILL.md\n"
    )
    return root


def test_load_bundle_parses_manifest_and_walks_dirs(tmp_path):
    root = _make_bundle(tmp_path)
    skills = load_bundle(root)
    by_name = {s.name: s for s in skills}
    assert set(by_name) == {"security-review", "pr-template"}

    sec = by_name["security-review"]
    assert isinstance(sec, BundledSkill)
    assert sec.version == "1.0.0"
    assert sec.requirement == "mandatory"
    assert sec.description.startswith("Review the current diff")
    paths = {f.path for f in sec.files}
    assert paths == {"SKILL.md", "helper.sh"}

    pr = by_name["pr-template"]
    assert pr.requirement == "recommended"
    assert pr.version == "0.2.0"
    assert {f.path for f in pr.files} == {"SKILL.md"}


def test_load_bundle_computes_real_sha256(tmp_path):
    root = _make_bundle(tmp_path)
    skills = load_bundle(root)
    sec = next(s for s in skills if s.name == "security-review")
    skill_md = next(f for f in sec.files if f.path == "SKILL.md")
    expected = hashlib.sha256(b"# security-review SKILL.md\n").hexdigest()
    assert isinstance(skill_md, BundledFile)
    assert skill_md.sha256 == expected
    assert skill_md.size_bytes == len(b"# security-review SKILL.md\n")


def test_load_bundle_missing_skill_dir_raises(tmp_path):
    """A skill declared in manifest.yaml without a corresponding mandatory/
    or recommended/ dir is a build error."""
    _write(
        tmp_path / "manifest.yaml",
        """\
skills:
  - name: missing-skill
    version: 1.0.0
    requirement: mandatory
    description: nope
""",
    )
    with pytest.raises(FileNotFoundError):
        load_bundle(tmp_path)


def test_load_bundle_returns_empty_list_when_no_manifest(tmp_path):
    """Defensive: rig bootstrap should never crash if skill-bundle/ exists
    but manifest.yaml hasn't been committed yet."""
    assert load_bundle(tmp_path) == []


def test_load_bundle_manifest_path_resolution(tmp_path):
    """Mandatory + recommended dirs nest by requirement, name keys the inner
    dir name. Anti: don't accidentally pick up files from the wrong tier."""
    root = _make_bundle(tmp_path)
    # Sneak a stray file into the wrong tier — the loader must NOT include it.
    _write(root / "recommended" / "security-review" / "SKILL.md", "WRONG\n")
    skills = load_bundle(root)
    sec = next(s for s in skills if s.name == "security-review")
    # Should still be reading the manifest-declared mandatory/ side.
    skill_md = next(f for f in sec.files if f.path == "SKILL.md")
    assert (
        "WRONG" not in (root / "mandatory" / "security-review" / "SKILL.md").read_text()
    )
    assert (
        skill_md.sha256 == hashlib.sha256(b"# security-review SKILL.md\n").hexdigest()
    )
