"""cc-agent reconcile module — httpx-based port of bin/reconcile-skills.py.

Same algorithm:
1. GET /api/skills/manifest with the per-user bearer + X-CC-Agent-Machine-Id.
2. For each manifest skill: ensure every listed file matches its SHA-256;
   download via GET /api/skills/content/{name}/{version}/{path} when drift.
3. For each previously-owned skill not in this manifest: rmtree.

State file `<skills_dir>/.cfo-reconcile.json` records `{"owned": [...names],
"last_run": <epoch>}`. Hand-installed skills (never in `owned`) are never
touched, mirroring M5.

On HTTP 401: raise `ReconcileUnauthorised` so the daemon can short-circuit
its retry loop.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

import httpx


STATE_FILE_NAME = ".cfo-reconcile.json"


class ReconcileError(Exception):
    pass


class ReconcileUnauthorised(ReconcileError):
    """HTTP 401 — token rejected, revoked, or machine-id mismatch."""


@dataclass(frozen=True)
class ReconcileContext:
    api_url: str
    token: str
    machine_id: str
    skills_dir: Path
    timeout_s: float = 30.0


@dataclass
class ReconcileResult:
    changes_count: int = 0
    removed: List[str] = field(default_factory=list)
    log: List[str] = field(default_factory=list)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_state(state_path: Path) -> dict:
    if not state_path.exists():
        return {"owned": [], "last_run": None}
    try:
        return json.loads(state_path.read_text())
    except (OSError, ValueError):
        return {"owned": [], "last_run": None}


def _write_state(state_path: Path, owned: list[str]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(
            {"owned": sorted(set(owned)), "last_run": int(time.time())},
            indent=2,
        )
    )


def _headers(ctx: ReconcileContext) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {ctx.token}",
        "X-CC-Agent-Machine-Id": ctx.machine_id,
    }


def _check_resp(resp: httpx.Response) -> None:
    if resp.status_code == 401:
        raise ReconcileUnauthorised(resp.text or "unauthorised")
    resp.raise_for_status()


def _process_skill(
    client: httpx.Client,
    skill: dict,
    ctx: ReconcileContext,
    result: ReconcileResult,
) -> None:
    name = skill["name"]
    target = ctx.skills_dir / name
    for f in skill.get("files", []) or []:
        rel = f["path"]
        expected = f["sha256"]
        dest = target / rel
        if dest.exists():
            local = _sha256(dest.read_bytes())
            if local == expected:
                continue
            result.log.append(f"update {name}/{rel} (sha drift)")
        else:
            result.log.append(f"add {name}/{rel}")
        url = ctx.api_url.rstrip("/") + f["url"]
        r = client.get(url, headers=_headers(ctx), timeout=ctx.timeout_s)
        _check_resp(r)
        body = r.content
        got = _sha256(body)
        if got != expected:
            raise ReconcileError(
                f"sha256 mismatch for {name}/{rel}: manifest={expected} got={got}"
            )
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
        result.changes_count += 1


def run_once(ctx: ReconcileContext) -> ReconcileResult:
    ctx.skills_dir.mkdir(parents=True, exist_ok=True)
    state_path = ctx.skills_dir / STATE_FILE_NAME
    state = _read_state(state_path)
    result = ReconcileResult()

    with httpx.Client() as client:
        manifest_url = ctx.api_url.rstrip("/") + "/api/skills/manifest"
        r = client.get(manifest_url, headers=_headers(ctx), timeout=ctx.timeout_s)
        _check_resp(r)
        manifest = r.json()

        names_in_manifest: set[str] = set()
        for skill in manifest.get("skills", []):
            names_in_manifest.add(skill["name"])
            _process_skill(client, skill, ctx, result)

    prev_owned = list(state.get("owned", []))
    for name in prev_owned:
        if name in names_in_manifest:
            continue
        path = ctx.skills_dir / name
        if path.exists() and path.is_dir():
            shutil.rmtree(path)
            result.removed.append(name)
            result.log.append(f"remove {name}")

    _write_state(state_path, sorted(names_in_manifest))
    return result
