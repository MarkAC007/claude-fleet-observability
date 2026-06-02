"""M5 step 5 — bundle seeding into skills_registry on app startup.

Lifespan calls `seed_bundle(store, load_bundle(root))`. Idempotent: re-runs
don't duplicate rows or overwrite admin lifecycle decisions (deprecated_at
must stick across container restarts).
"""

from pathlib import Path

from cfo_web.skill_bundle import BundledFile, BundledSkill
from cfo_web.skills import seed_bundle
from cfo_web.skills_store import InMemorySkillsRegistryStore


def _fake_bundle() -> list[BundledSkill]:
    return [
        BundledSkill(
            name="security-review",
            version="1.0.0",
            requirement="mandatory",
            description="security review skill",
            files=(BundledFile(path="SKILL.md", sha256="aaaa", size_bytes=10),),
            skill_dir=Path("/app/skill-bundle/mandatory/security-review"),
        ),
        BundledSkill(
            name="pr-template",
            version="0.2.0",
            requirement="recommended",
            description="pr template",
            files=(BundledFile(path="SKILL.md", sha256="bbbb", size_bytes=10),),
            skill_dir=Path("/app/skill-bundle/recommended/pr-template"),
        ),
    ]


def test_seed_inserts_each_bundled_skill_as_approved():
    store = InMemorySkillsRegistryStore()
    seed_bundle(store, _fake_bundle())
    rows = store.list()
    assert {r.name for r in rows} == {"security-review", "pr-template"}
    for r in rows:
        assert r.status == "approved"
        assert r.source == "bundled"


def test_seed_idempotent_no_dup_no_clobber_of_lifecycle():
    store = InMemorySkillsRegistryStore()
    seed_bundle(store, _fake_bundle())
    sec = store.get_by_name_version("security-review", "1.0.0")
    assert sec is not None
    # Admin deprecates the bundled row.
    store.deprecate(sec.id, actor_user_id=42)
    # Re-seed (mimics container restart).
    seed_bundle(store, _fake_bundle())
    sec2 = store.get_by_name_version("security-review", "1.0.0")
    assert sec2 is not None
    assert sec2.id == sec.id  # no duplicate row
    assert sec2.status == "deprecated"  # lifecycle preserved


def test_seed_refreshes_manifest_json_when_files_change():
    store = InMemorySkillsRegistryStore()
    seed_bundle(store, _fake_bundle())
    # Same skill, different file SHA — simulates a rebuilt image.
    new_bundle = [
        BundledSkill(
            name="security-review",
            version="1.0.0",
            requirement="mandatory",
            description="security review skill",
            files=(BundledFile(path="SKILL.md", sha256="CHANGED", size_bytes=10),),
            skill_dir=Path("/app/skill-bundle/mandatory/security-review"),
        ),
    ]
    seed_bundle(store, new_bundle)
    sec = store.get_by_name_version("security-review", "1.0.0")
    assert sec is not None
    assert sec.manifest_json["files"][0]["sha256"] == "CHANGED"
