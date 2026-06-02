"""cc-agent connect — claim an OTC and write the bearer to disk.

Exit codes:
- 0  — success.
- 2  — server returned 4xx (expired / already-claimed / unknown OTC).
- 3  — network error reaching the dashboard.
- 4  — local I/O failure writing the token file.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx

from cc_agent.config import token_path
from cc_agent.machine import resolve_machine_id


def _write_token_file(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Atomic write — temp file in the same dir, fsync, rename, set mode.
    fd, tmp = tempfile.mkstemp(prefix=".token.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def run(*, api_url: str, code: str, machine_name: Optional[str]) -> int:
    machine_id = resolve_machine_id()
    body = {
        "code": code,
        "machine_id": machine_id,
        "machine_name": machine_name,
    }
    url = api_url.rstrip("/") + "/api/agent/claim"
    try:
        resp = httpx.post(url, json=body, timeout=10.0)
    except httpx.HTTPError as exc:
        print(f"cc-agent connect: network error: {exc}")
        return 3

    if resp.status_code in (200, 201):
        data = resp.json()
        token = data.get("token")
        if not token:
            print("cc-agent connect: server response missing token")
            return 2
        path = token_path()
        # Store the LOCAL machine_id (what we sent) — that's what every
        # subsequent X-CC-Agent-Machine-Id header must carry to match the
        # server's stored row. The server's echo is informational only.
        payload = {
            "token": token,
            "machine_id": machine_id,
            "machine_name": machine_name,
            "api_url": api_url,
            "issued_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            _write_token_file(path, payload)
        except OSError as exc:
            print(f"cc-agent connect: token-file write failed: {exc}")
            return 4
        print(f"cc-agent connect: bearer issued for machine_id={payload['machine_id']}")
        return 0

    # 4xx — code expired / already-claimed / unknown.
    print(f"cc-agent connect: server rejected claim ({resp.status_code}): {resp.text}")
    return 2
