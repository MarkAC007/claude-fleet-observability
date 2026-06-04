"""cc-agent run — single reconcile cycle.

Reads the token file, builds a `ReconcileContext`, calls `reconcile.run_once`,
exits 0 on success / non-zero on transport or auth failure.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from cc_agent import reconcile
from cc_agent.config import token_path


def _load_ctx(
    api_url_override: Optional[str], skills_dir: Optional[str]
) -> reconcile.ReconcileContext:
    tp = token_path()
    if not tp.exists():
        raise FileNotFoundError(
            f"no token at {tp} — run `cc-agent connect` first",
        )
    data = json.loads(tp.read_text())
    api_url = api_url_override or data["api_url"]
    sd = (
        Path(skills_dir).expanduser()
        if skills_dir
        else Path.home() / ".claude" / "skills"
    )
    return reconcile.ReconcileContext(
        api_url=api_url,
        token=data["token"],
        machine_id=data["machine_id"],
        skills_dir=sd,
    )


def run(*, api_url: Optional[str], skills_dir: Optional[str]) -> int:
    try:
        ctx = _load_ctx(api_url, skills_dir)
    except FileNotFoundError as exc:
        print(f"cc-agent run: {exc}")
        return 4
    try:
        result = reconcile.run_once(ctx)
    except reconcile.ReconcileUnauthorised:
        print("cc-agent run: bearer rejected (revoked or machine-id mismatch)")
        return 1
    except reconcile.ReconcileError as exc:
        print(f"cc-agent run: reconcile error: {exc}")
        return 2

    print(
        f"cc-agent run: {result.changes_count} file change(s), "
        f"{len(result.removed)} skill(s) removed"
    )
    return 0
