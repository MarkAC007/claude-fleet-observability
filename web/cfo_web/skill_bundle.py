"""M5 build-time skill bundle loader.

Reads `skill-bundle/manifest.yaml` + walks `mandatory/<name>/` and
`recommended/<name>/` directories. For each declared skill, computes a
per-file SHA-256 + size so the manifest endpoint can serve drift-detection
metadata to the reconcile script.

Pure function: takes a Path, returns `list[BundledSkill]`. Lifespan hooks
this in step 5.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import yaml


@dataclass(frozen=True)
class BundledFile:
    path: str  # relative to the skill dir (e.g., "SKILL.md")
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class BundledSkill:
    name: str
    version: str
    requirement: str  # 'mandatory' | 'recommended'
    description: str
    files: tuple[BundledFile, ...]
    skill_dir: Path  # absolute path to the on-disk skill dir


def _hash_file(p: Path) -> BundledFile:
    h = hashlib.sha256()
    data = p.read_bytes()
    h.update(data)
    return BundledFile(path=p.name, sha256=h.hexdigest(), size_bytes=len(data))


def _walk_skill_dir(root: Path) -> tuple[BundledFile, ...]:
    """One-level walk — skills are flat dirs of `SKILL.md` + sibling files
    (user-level Claude Code skill convention, memory:pattern)."""
    out: list[BundledFile] = []
    for f in sorted(root.iterdir()):
        if f.is_file():
            out.append(_hash_file(f))
    return tuple(out)


def load_bundle(root: Path) -> list[BundledSkill]:
    """Parse manifest.yaml and walk each declared skill's tier directory.

    Args:
      root: the `skill-bundle/` directory (must contain `manifest.yaml`).

    Returns: list of BundledSkill, ordered by name. Empty list when
    manifest.yaml is absent (cold-start safety — never raise during boot).

    Raises FileNotFoundError when manifest.yaml exists but declares a skill
    whose tier-directory is missing (a real build error).
    """
    manifest_path = root / "manifest.yaml"
    if not manifest_path.exists():
        return []
    doc = yaml.safe_load(manifest_path.read_text()) or {}
    entries: Iterable[dict] = doc.get("skills", [])
    out: list[BundledSkill] = []
    for entry in entries:
        name = entry["name"]
        version = entry["version"]
        requirement = entry["requirement"]
        description = entry.get("description", "")
        tier_dir = root / requirement / name
        if not tier_dir.exists() or not tier_dir.is_dir():
            raise FileNotFoundError(
                f"skill-bundle declares {requirement}/{name} but {tier_dir} is missing"
            )
        files = _walk_skill_dir(tier_dir)
        out.append(
            BundledSkill(
                name=name,
                version=version,
                requirement=requirement,
                description=description,
                files=files,
                skill_dir=tier_dir,
            )
        )
    out.sort(key=lambda s: s.name)
    return out
