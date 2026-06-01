"""M5 skills + opt-ins stores — Protocol + InMemory impls.

Two stores back the §7 skill governance state machine and per-user
recommended-skill opt-ins:

- `SkillsRegistryStore` — multi-row `skills_registry`. Lifecycle transitions
  (`submit`, `approve`, `reject`, `revise`, `deprecate`) enforce legal moves
  per the §7 state diagram (`draft→review→approved→rejected→deprecated`).
  `upsert_bundled` is the idempotent path the lifespan bundle seeder uses —
  it refreshes `manifest_json` (file SHA-256s) on every restart but never
  overwrites lifecycle state once an admin has acted (`approved_at`,
  `deprecated_at`).
- `SkillOptinsStore` — multi-row `skill_optins`. Keyed by `(user_id,
  skill_name)`; opt-ins survive version bumps.

The InMemory impls keep unit tests in-process. A psycopg-backed impl swaps
in via a `set_skills_store()` / `set_optins_store()` wiring helper following
the M2 UserStore pattern (memory:pattern).

Lifecycle is encoded as a closed-set dispatch table (memory:pattern) so user
input never reaches a freeform code path — `_LEGAL_TRANSITIONS` maps each
state to the set of states it can move to.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Iterable, Protocol


_LEGAL_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"review"}),
    "review": frozenset({"approved", "rejected"}),
    "approved": frozenset({"deprecated"}),
    "rejected": frozenset({"draft"}),
    "deprecated": frozenset(),
}


@dataclass(frozen=True)
class Skill:
    id: int
    name: str
    version: str
    status: str
    source: str
    requirement: str
    owner_user_id: int | None
    description: str
    manifest_json: dict
    signature: str | None
    created_at: datetime
    submitted_at: datetime | None
    approved_at: datetime | None
    approved_by_user_id: int | None
    rejected_at: datetime | None
    rejected_by_user_id: int | None
    rejection_reason: str | None
    deprecated_at: datetime | None
    deprecated_by_user_id: int | None


class SkillsRegistryStore(Protocol):
    def create_draft(
        self,
        *,
        name: str,
        version: str,
        requirement: str,
        owner_user_id: int | None,
        description: str,
        manifest_json: dict,
    ) -> Skill: ...
    def upsert_bundled(
        self,
        *,
        name: str,
        version: str,
        requirement: str,
        description: str,
        manifest_json: dict,
    ) -> Skill: ...
    def get(self, skill_id: int) -> Skill | None: ...
    def get_by_name_version(self, name: str, version: str) -> Skill | None: ...
    def list(
        self,
        *,
        status: str | None = None,
        requirement: str | None = None,
    ) -> list[Skill]: ...
    def latest_approved(self, name: str) -> Skill | None: ...
    def submit(self, skill_id: int, *, actor_user_id: int | None) -> Skill: ...
    def approve(self, skill_id: int, *, actor_user_id: int | None) -> Skill: ...
    def reject(
        self,
        skill_id: int,
        *,
        actor_user_id: int | None,
        reason: str,
    ) -> Skill: ...
    def revise(self, skill_id: int, *, actor_user_id: int | None) -> Skill: ...
    def deprecate(self, skill_id: int, *, actor_user_id: int | None) -> Skill: ...


class SkillOptinsStore(Protocol):
    def optin(self, *, user_id: int, skill_name: str) -> None: ...
    def optout(self, *, user_id: int, skill_name: str) -> None: ...
    def list_for_user(self, user_id: int) -> list[str]: ...


# ---------- in-memory impls -------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _version_key(v: str) -> tuple:
    # Lexicographic dotted-numeric ordering; safe for x.y.z. Non-numeric
    # segments fall back to the literal string so we still sort deterministically.
    out: list = []
    for part in v.split("."):
        try:
            out.append((0, int(part)))
        except ValueError:
            out.append((1, part))
    return tuple(out)


@dataclass
class InMemorySkillsRegistryStore:
    _rows: dict[int, Skill] = field(default_factory=dict)
    _next_id: int = 1

    def _insert(self, skill: Skill) -> Skill:
        self._rows[skill.id] = skill
        return skill

    def _replace(self, skill_id: int, **changes: Any) -> Skill:
        cur = self._rows[skill_id]
        new = replace(cur, **changes)
        self._rows[skill_id] = new
        return new

    def _check(self, cur_status: str, next_status: str) -> None:
        if next_status not in _LEGAL_TRANSITIONS[cur_status]:
            raise ValueError(
                f"illegal transition {cur_status}->{next_status}"
            )

    def create_draft(
        self,
        *,
        name: str,
        version: str,
        requirement: str,
        owner_user_id: int | None,
        description: str,
        manifest_json: dict,
    ) -> Skill:
        skill_id = self._next_id
        self._next_id += 1
        return self._insert(
            Skill(
                id=skill_id,
                name=name,
                version=version,
                status="draft",
                source="uploaded",
                requirement=requirement,
                owner_user_id=owner_user_id,
                description=description,
                manifest_json=manifest_json,
                signature=None,
                created_at=_now(),
                submitted_at=None,
                approved_at=None,
                approved_by_user_id=None,
                rejected_at=None,
                rejected_by_user_id=None,
                rejection_reason=None,
                deprecated_at=None,
                deprecated_by_user_id=None,
            )
        )

    def upsert_bundled(
        self,
        *,
        name: str,
        version: str,
        requirement: str,
        description: str,
        manifest_json: dict,
    ) -> Skill:
        """Idempotent bundle-seed path. Lifecycle decisions (`deprecated_at`,
        custom `approved_by_user_id`) are preserved across re-seeds; only
        `manifest_json` and `description` refresh."""
        existing = self.get_by_name_version(name, version)
        if existing is None:
            skill_id = self._next_id
            self._next_id += 1
            return self._insert(
                Skill(
                    id=skill_id,
                    name=name,
                    version=version,
                    status="approved",
                    source="bundled",
                    requirement=requirement,
                    owner_user_id=None,
                    description=description,
                    manifest_json=manifest_json,
                    signature=None,
                    created_at=_now(),
                    submitted_at=None,
                    approved_at=_now(),
                    approved_by_user_id=None,
                    rejected_at=None,
                    rejected_by_user_id=None,
                    rejection_reason=None,
                    deprecated_at=None,
                    deprecated_by_user_id=None,
                )
            )
        return self._replace(
            existing.id,
            description=description,
            manifest_json=manifest_json,
            requirement=requirement,
        )

    def get(self, skill_id: int) -> Skill | None:
        return self._rows.get(skill_id)

    def get_by_name_version(self, name: str, version: str) -> Skill | None:
        for s in self._rows.values():
            if s.name == name and s.version == version:
                return s
        return None

    def list(
        self,
        *,
        status: str | None = None,
        requirement: str | None = None,
    ) -> list[Skill]:
        out: Iterable[Skill] = self._rows.values()
        if status is not None:
            out = [s for s in out if s.status == status]
        if requirement is not None:
            out = [s for s in out if s.requirement == requirement]
        return sorted(out, key=lambda s: (s.name, _version_key(s.version)))

    def latest_approved(self, name: str) -> Skill | None:
        candidates = [
            s for s in self._rows.values() if s.name == name and s.status == "approved"
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda s: _version_key(s.version), reverse=True)
        return candidates[0]

    def submit(self, skill_id: int, *, actor_user_id: int | None) -> Skill:
        cur = self._rows[skill_id]
        self._check(cur.status, "review")
        return self._replace(skill_id, status="review", submitted_at=_now())

    def approve(self, skill_id: int, *, actor_user_id: int | None) -> Skill:
        cur = self._rows[skill_id]
        self._check(cur.status, "approved")
        return self._replace(
            skill_id,
            status="approved",
            approved_at=_now(),
            approved_by_user_id=actor_user_id,
        )

    def reject(
        self,
        skill_id: int,
        *,
        actor_user_id: int | None,
        reason: str,
    ) -> Skill:
        cur = self._rows[skill_id]
        self._check(cur.status, "rejected")
        return self._replace(
            skill_id,
            status="rejected",
            rejected_at=_now(),
            rejected_by_user_id=actor_user_id,
            rejection_reason=reason,
        )

    def revise(self, skill_id: int, *, actor_user_id: int | None) -> Skill:
        cur = self._rows[skill_id]
        self._check(cur.status, "draft")
        # Clear rejection info on re-draft.
        return self._replace(
            skill_id,
            status="draft",
            rejection_reason=None,
            rejected_at=None,
            rejected_by_user_id=None,
        )

    def deprecate(self, skill_id: int, *, actor_user_id: int | None) -> Skill:
        cur = self._rows[skill_id]
        self._check(cur.status, "deprecated")
        return self._replace(
            skill_id,
            status="deprecated",
            deprecated_at=_now(),
            deprecated_by_user_id=actor_user_id,
        )


@dataclass
class InMemorySkillOptinsStore:
    _rows: set[tuple[int, str]] = field(default_factory=set)

    def optin(self, *, user_id: int, skill_name: str) -> None:
        self._rows.add((user_id, skill_name))

    def optout(self, *, user_id: int, skill_name: str) -> None:
        self._rows.discard((user_id, skill_name))

    def list_for_user(self, user_id: int) -> list[str]:
        return sorted(name for uid, name in self._rows if uid == user_id)


# ---------- module-level singletons (M2 wiring pattern) ---------------------


_skills_store: SkillsRegistryStore = InMemorySkillsRegistryStore()
_optins_store: SkillOptinsStore = InMemorySkillOptinsStore()


def get_skills_store() -> SkillsRegistryStore:
    return _skills_store


def set_skills_store(store: SkillsRegistryStore) -> None:
    global _skills_store
    _skills_store = store


def get_optins_store() -> SkillOptinsStore:
    return _optins_store


def set_optins_store(store: SkillOptinsStore) -> None:
    global _optins_store
    _optins_store = store
