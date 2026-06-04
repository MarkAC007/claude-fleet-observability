"""cc-agent backfill — local Claude Code JSONL → OTLP HTTP logs.

Scans `~/.claude/projects/*/*.jsonl` (Claude Code's session log directory,
per DESIGN §2) and ships each unseen record to the configured OTLP HTTP
endpoint as a `LogRecord` with `event.name` matching the ClickHouse §4
canonical names (e.g. `claude_code.user_prompt`).

State file `~/.config/cc-agent/backfill.json` maps file paths to
`{inode, size, last_offset}`; on subsequent runs, only bytes past
`last_offset` are read. A file whose inode changes (rotation) is treated
as a new file.

Records with neither `account_uuid` nor `enduser_id` are dropped — without
an identity the dashboard cannot scope them per DESIGN §5.

Auth: the `--otlp-token` flag is the **org-shared OTEL bearer**, NOT the
per-user cc-agent token. The backfill subcommand does NOT read the
per-user token file.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Iterator, Optional

import httpx

from cc_agent.config import backfill_state_path


_OTLP_BATCH = 100


def _claude_projects_root() -> Path:
    home = os.environ.get("HOME") or str(Path.home())
    return Path(home) / ".claude" / "projects"


def _load_state(path: Path) -> dict:
    if not path.exists():
        return {"files": {}}
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {"files": {}}


def _write_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2))


def _to_log_record(line: dict) -> Optional[dict]:
    """Translate one Claude Code JSONL line to an OTLP LogRecord dict.

    Returns None when the record lacks identity.
    """
    account_uuid = line.get("account_uuid")
    enduser_id = line.get("enduser_id")
    if not account_uuid and not enduser_id:
        return None

    name_short = line.get("event_name") or "user_prompt"
    canonical = name_short if "." in name_short else f"claude_code.{name_short}"

    attrs = [{"key": "event.name", "value": {"stringValue": name_short}}]
    if account_uuid:
        attrs.append({"key": "account_uuid", "value": {"stringValue": account_uuid}})
    if enduser_id:
        attrs.append({"key": "enduser_id", "value": {"stringValue": enduser_id}})

    return {
        "timeUnixNano": str(int(time.time() * 1e9)),
        "severityText": "INFO",
        "body": {"stringValue": canonical},
        "attributes": attrs,
    }


def _emit_batch(
    client: httpx.Client, url: str, token: Optional[str], records: list[dict]
) -> None:
    if not records:
        return
    body = {
        "resourceLogs": [
            {
                "resource": {
                    "attributes": [
                        {
                            "key": "service.name",
                            "value": {"stringValue": "claude-code"},
                        },
                    ],
                },
                "scopeLogs": [
                    {
                        "scope": {"name": "cc-agent.backfill"},
                        "logRecords": records,
                    },
                ],
            },
        ],
    }
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    resp = client.post(url, headers=headers, json=body, timeout=30.0)
    resp.raise_for_status()


def _iter_new_lines(path: Path, prev: dict) -> Iterator[str]:
    """Yield lines in `path` past prev['last_offset'].

    If `path`'s inode has changed since prev['inode'] (rotation), the offset
    resets to 0.
    """
    try:
        st = path.stat()
    except OSError:
        return
    inode = st.st_ino
    last = prev.get("last_offset", 0) if prev.get("inode") == inode else 0
    if st.st_size <= last:
        return
    with path.open("r", encoding="utf-8") as f:
        f.seek(last)
        for line in f:
            line = line.rstrip("\n")
            if line:
                yield line


def run(*, otlp_url: str, otlp_token: Optional[str]) -> int:
    state_path = backfill_state_path()
    state = _load_state(state_path)
    files_state: dict = dict(state.get("files", {}))

    root = _claude_projects_root()
    if not root.exists():
        return 0

    sent = 0
    with httpx.Client() as client:
        for jsonl in sorted(root.rglob("*.jsonl")):
            key = str(jsonl)
            prev = files_state.get(key, {})
            buf: list[dict] = []
            for line in _iter_new_lines(jsonl, prev):
                try:
                    payload = json.loads(line)
                except ValueError:
                    continue
                rec = _to_log_record(payload)
                if rec is None:
                    continue
                buf.append(rec)
                if len(buf) >= _OTLP_BATCH:
                    _emit_batch(client, otlp_url, otlp_token, buf)
                    sent += len(buf)
                    buf.clear()
            _emit_batch(client, otlp_url, otlp_token, buf)
            sent += len(buf)
            try:
                st = jsonl.stat()
            except OSError:
                continue
            files_state[key] = {
                "inode": st.st_ino,
                "size": st.st_size,
                "last_offset": st.st_size,
            }

    state["files"] = files_state
    _write_state(state_path, state)
    print(f"cc-agent backfill: shipped {sent} record(s)")
    return 0
