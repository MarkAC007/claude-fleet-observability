"""M5 step 12 — the repo-committed skill-bundle/ ships at least one
mandatory + one recommended skill so the lifespan seeder and the e2e test
have real data to work against.

Each skill follows the user-level Claude Code skill convention
(memory:pattern): a dir with SKILL.md whose YAML frontmatter `name` field
matches the dir name.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BUNDLE = REPO_ROOT / "skill-bundle"


def test_manifest_yaml_exists():
    assert (BUNDLE / "manifest.yaml").exists()


def test_manifest_loadable_and_declares_three_skills():
    from cfo_web.skill_bundle import load_bundle

    skills = load_bundle(BUNDLE)
    names = {s.name for s in skills}
    # At least these three; future drops can add more.
    assert {"security-review", "pr-template", "commit-helper"}.issubset(names)


def test_each_skill_has_skill_md_with_matching_frontmatter_name():
    """memory:pattern — name in YAML frontmatter MUST match dir name so
    Claude Code discovery picks it up after the reconcile script lands it."""
    from cfo_web.skill_bundle import load_bundle

    for s in load_bundle(BUNDLE):
        skill_md = s.skill_dir / "SKILL.md"
        assert skill_md.exists(), f"{s.name} missing SKILL.md"
        text = skill_md.read_text()
        m = re.search(r"^name:\s*(\S+)", text, re.MULTILINE)
        assert m is not None, f"{s.name} SKILL.md missing `name:` frontmatter"
        assert m.group(1) == s.name


def test_mandatory_and_recommended_tiers_present():
    from cfo_web.skill_bundle import load_bundle

    bundle = load_bundle(BUNDLE)
    by_req = {s.requirement for s in bundle}
    assert "mandatory" in by_req
    assert "recommended" in by_req
