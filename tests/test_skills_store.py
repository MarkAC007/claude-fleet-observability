"""M5 step 2 — SkillsRegistryStore + SkillOptinsStore (Protocol + InMemory).

Round-trips the full §7 lifecycle and per-user opt-in tracking. The InMemory
impl keeps unit tests in-process; a psycopg impl will swap in via
`set_skills_store()` in a later step using the M2 UserStore pattern
(memory:pattern — UserStore Protocol with InMemory impl).
"""

import pytest

from cfo_web.skills_store import (
    InMemorySkillOptinsStore,
    InMemorySkillsRegistryStore,
    Skill,
)


# ---------- registry --------------------------------------------------------


def test_create_draft_returns_row_in_draft_state():
    store = InMemorySkillsRegistryStore()
    s = store.create_draft(
        name="pr-template",
        version="1.0.0",
        requirement="recommended",
        owner_user_id=42,
        description="git PR templater",
        manifest_json={"files": []},
    )
    assert isinstance(s, Skill)
    assert s.status == "draft"
    assert s.source == "uploaded"
    assert s.requirement == "recommended"
    assert s.id > 0
    assert s.approved_at is None
    assert s.rejected_at is None
    assert s.deprecated_at is None


def test_lifecycle_draft_to_review_to_approved():
    store = InMemorySkillsRegistryStore()
    s = store.create_draft(
        name="security-review",
        version="1.0.0",
        requirement="mandatory",
        owner_user_id=1,
        description="",
        manifest_json={"files": []},
    )
    s = store.submit(s.id, actor_user_id=1)
    assert s.status == "review"
    assert s.submitted_at is not None
    s = store.approve(s.id, actor_user_id=99)
    assert s.status == "approved"
    assert s.approved_by_user_id == 99
    assert s.approved_at is not None


def test_lifecycle_review_to_rejected_then_back_to_draft():
    store = InMemorySkillsRegistryStore()
    s = store.create_draft(
        name="weird-skill",
        version="0.1.0",
        requirement="recommended",
        owner_user_id=2,
        description="",
        manifest_json={"files": []},
    )
    s = store.submit(s.id, actor_user_id=2)
    s = store.reject(s.id, actor_user_id=99, reason="not aligned with policy")
    assert s.status == "rejected"
    assert s.rejection_reason == "not aligned with policy"
    assert s.rejected_by_user_id == 99
    # Author revises → back to draft.
    s = store.revise(s.id, actor_user_id=2)
    assert s.status == "draft"


def test_lifecycle_deprecate_from_approved():
    store = InMemorySkillsRegistryStore()
    s = store.create_draft(
        name="legacy-skill",
        version="1.0.0",
        requirement="recommended",
        owner_user_id=1,
        description="",
        manifest_json={"files": []},
    )
    s = store.submit(s.id, actor_user_id=1)
    s = store.approve(s.id, actor_user_id=99)
    s = store.deprecate(s.id, actor_user_id=99)
    assert s.status == "deprecated"
    assert s.deprecated_at is not None
    assert s.deprecated_by_user_id == 99


def test_illegal_transition_raises():
    store = InMemorySkillsRegistryStore()
    s = store.create_draft(
        name="x",
        version="1.0.0",
        requirement="mandatory",
        owner_user_id=1,
        description="",
        manifest_json={"files": []},
    )
    # draft -> approved is illegal; must go via review.
    with pytest.raises(ValueError):
        store.approve(s.id, actor_user_id=99)
    # draft -> deprecated is illegal.
    with pytest.raises(ValueError):
        store.deprecate(s.id, actor_user_id=99)
    s = store.submit(s.id, actor_user_id=1)
    s = store.approve(s.id, actor_user_id=99)
    # approved -> review is illegal.
    with pytest.raises(ValueError):
        store.submit(s.id, actor_user_id=99)
    s = store.deprecate(s.id, actor_user_id=99)
    # deprecated -> approved is illegal.
    with pytest.raises(ValueError):
        store.approve(s.id, actor_user_id=99)


def test_upsert_bundled_idempotent_keeps_lifecycle_state():
    store = InMemorySkillsRegistryStore()
    first = store.upsert_bundled(
        name="b",
        version="1.0.0",
        requirement="mandatory",
        description="bundled",
        manifest_json={"files": [{"path": "SKILL.md", "sha256": "a"}]},
    )
    assert first.status == "approved"
    assert first.source == "bundled"
    # Admin deprecates the bundled row.
    deprecated = store.deprecate(first.id, actor_user_id=99)
    assert deprecated.status == "deprecated"
    # Re-running seed must NOT clobber the deprecated status; only the
    # manifest_json may refresh.
    again = store.upsert_bundled(
        name="b",
        version="1.0.0",
        requirement="mandatory",
        description="bundled-different",
        manifest_json={"files": [{"path": "SKILL.md", "sha256": "b"}]},
    )
    assert again.id == first.id
    assert again.status == "deprecated"
    assert again.manifest_json == {"files": [{"path": "SKILL.md", "sha256": "b"}]}


def test_list_filters_by_status_and_requirement():
    store = InMemorySkillsRegistryStore()
    store.upsert_bundled(
        name="a",
        version="1.0.0",
        requirement="mandatory",
        description="",
        manifest_json={"files": []},
    )
    store.create_draft(
        name="c",
        version="1.0.0",
        requirement="recommended",
        owner_user_id=1,
        description="",
        manifest_json={"files": []},
    )
    assert {x.name for x in store.list(status="approved")} == {"a"}
    assert {x.name for x in store.list(status="draft")} == {"c"}
    assert {x.name for x in store.list(requirement="mandatory")} == {"a"}


def test_latest_approved_returns_highest_version():
    store = InMemorySkillsRegistryStore()
    store.upsert_bundled(
        name="x",
        version="1.0.0",
        requirement="mandatory",
        description="",
        manifest_json={"files": []},
    )
    store.upsert_bundled(
        name="x",
        version="1.2.0",
        requirement="mandatory",
        description="",
        manifest_json={"files": []},
    )
    store.upsert_bundled(
        name="x",
        version="1.1.0",
        requirement="mandatory",
        description="",
        manifest_json={"files": []},
    )
    latest = store.latest_approved("x")
    assert latest is not None
    assert latest.version == "1.2.0"


# ---------- opt-ins ---------------------------------------------------------


def test_optins_per_user_idempotent_unique():
    store = InMemorySkillOptinsStore()
    store.optin(user_id=1, skill_name="pr-template")
    store.optin(user_id=1, skill_name="pr-template")  # idempotent
    store.optin(user_id=1, skill_name="commit-helper")
    store.optin(user_id=2, skill_name="pr-template")
    assert set(store.list_for_user(1)) == {"pr-template", "commit-helper"}
    assert set(store.list_for_user(2)) == {"pr-template"}


def test_optout_removes_only_caller_row():
    store = InMemorySkillOptinsStore()
    store.optin(user_id=1, skill_name="pr-template")
    store.optin(user_id=2, skill_name="pr-template")
    store.optout(user_id=1, skill_name="pr-template")
    assert store.list_for_user(1) == []
    assert store.list_for_user(2) == ["pr-template"]
