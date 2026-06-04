"""M5 step 11 — GET /api/skills/content/{name}/{version}/{path:path}.

Streams a file out of `skill-bundle/`. Same bearer auth as manifest.
"""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    from cfo_web import skills_store

    skills_store.set_skills_store(skills_store.InMemorySkillsRegistryStore())
    skills_store.set_optins_store(skills_store.InMemorySkillOptinsStore())
    yield


@pytest.fixture
def bundle(tmp_path):
    """A live skill-bundle/ on disk that the content endpoint can read."""
    root = tmp_path / "skill-bundle"
    sec_dir = root / "mandatory" / "security-review"
    sec_dir.mkdir(parents=True)
    (sec_dir / "SKILL.md").write_text("# security-review\n\ncontent here\n")
    (sec_dir / "helper.sh").write_text("#!/bin/sh\necho hi\n")
    return root


@pytest.fixture
def client(monkeypatch, bundle):
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-secret")
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc.example/")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "x")
    monkeypatch.setenv("CFO_OIDC_REDIRECT_URI", "http://localhost/auth/callback")
    monkeypatch.setenv("CFO_SKILL_BUNDLE_ROOT", str(bundle))
    monkeypatch.setenv("CFO_AGENT_TOKEN", "test-agent-token")
    from cfo_web.app import app

    return TestClient(app)


def _bearer():
    return {"Authorization": "Bearer test-agent-token"}


def _register(skill_name="security-review", version="1.0.0"):
    from cfo_web.skills_store import get_skills_store

    get_skills_store().upsert_bundled(
        name=skill_name,
        version=version,
        requirement="mandatory",
        description="",
        manifest_json={
            "files": [
                {"path": "SKILL.md", "sha256": "ignored", "size_bytes": 0},
            ]
        },
    )


def test_content_streams_skill_file(client):
    _register()
    r = client.get(
        "/api/skills/content/security-review/1.0.0/SKILL.md",
        headers=_bearer(),
    )
    assert r.status_code == 200
    assert "# security-review" in r.text


def test_content_404_when_skill_unknown(client):
    r = client.get(
        "/api/skills/content/no-such/1.0.0/SKILL.md",
        headers=_bearer(),
    )
    assert r.status_code == 404


def test_content_404_when_file_missing(client):
    _register()
    r = client.get(
        "/api/skills/content/security-review/1.0.0/no-such-file.md",
        headers=_bearer(),
    )
    assert r.status_code == 404


def test_content_requires_bearer(client):
    _register()
    r = client.get("/api/skills/content/security-review/1.0.0/SKILL.md")
    assert r.status_code == 401


def test_content_rejects_path_traversal(client):
    """Anti: ../ in the path must NOT escape the skill dir."""
    _register()
    r = client.get(
        "/api/skills/content/security-review/1.0.0/../../etc/passwd",
        headers=_bearer(),
    )
    assert r.status_code in (404, 400)
