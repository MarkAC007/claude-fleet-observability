"""M5 skills router + bundle seeder + manifest endpoint.

API surface (DESIGN §11):
- /api/skills/registry        — admin CRUD + lifecycle transitions
- /api/skills/optin/{name}    — current-session user opt-in/out
- /api/skills/manifest        — bearer-auth reconciler endpoint
- /api/skills/content/...     — bearer-auth content streaming

Endpoints land incrementally in subsequent steps; this module currently
exposes `seed_bundle()` for the lifespan call site.
"""

from __future__ import annotations

from typing import Iterable

from cfo_web.skill_bundle import BundledSkill
from cfo_web.skills_store import SkillsRegistryStore


def seed_bundle(
    store: SkillsRegistryStore,
    bundled: Iterable[BundledSkill],
) -> None:
    """Idempotent upsert of bundled skills into the registry.

    On first call (cold start): each bundled skill is inserted as
    `(source=bundled, status=approved, requirement=mandatory|recommended)`.
    On subsequent calls (container restart): only `manifest_json` and
    `description` refresh; lifecycle state (deprecation, custom approvers)
    is preserved by `upsert_bundled`.
    """
    for b in bundled:
        manifest_json = {
            "files": [
                {"path": f.path, "sha256": f.sha256, "size_bytes": f.size_bytes}
                for f in b.files
            ]
        }
        store.upsert_bundled(
            name=b.name,
            version=b.version,
            requirement=b.requirement,
            description=b.description,
            manifest_json=manifest_json,
        )
