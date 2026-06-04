#!/usr/bin/env python3
"""One-shot skill reconciler for claude-fleet-observability (M5).

Usage:
    python3 reconcile-skills.py \\
        --api-url https://cfo.acme.com \\
        --token-file /etc/cfo-agent.token \\
        --account-uuid acc_01H2X3Y4Z \\
        --skills-dir ~/.claude/skills

Reconciles a local skills directory against the dashboard's manifest
endpoint. Designed for execution via Ansible / Chef / Puppet / MDM
script-run — STDLIB ONLY (no pip install required on target hosts).

Behaviour:
- Fetches GET <api-url>/api/skills/manifest?<account_uuid|enduser_id>=...
  with Authorization: Bearer <token>.
- For each manifest entry: downloads files whose local SHA-256 differs
  from the manifest's sha256 (drift detection). Skips unchanged files.
- For each previously-owned skill dir NOT in the current manifest:
  removes the dir (rmtree). Ownership is tracked in
  <skills-dir>/.cfo-reconcile.json so user-installed personal skills are
  never touched.
- Exits 0 on success, non-zero on any I/O / HTTP / hashing error.
- --dry-run prints what would change without writing anything.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

STATE_FILE_NAME = ".cfo-reconcile.json"


def _parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="reconcile-skills",
        description="Reconcile ~/.claude/skills against the cfo manifest.",
    )
    p.add_argument(
        "--api-url", required=True, help="Dashboard root URL, e.g. https://cfo.acme.com"
    )
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument(
        "--token", help="Bearer token literal (visible in ps aux — prefer --token-file)"
    )
    g.add_argument("--token-file", help="Path to a file containing the bearer token")
    g2 = p.add_mutually_exclusive_group(required=True)
    g2.add_argument("--account-uuid", help="OAuth user's account_uuid")
    g2.add_argument("--enduser-id", help="Non-OAuth enduser_id (e.g. email)")
    p.add_argument(
        "--skills-dir",
        default=str(Path.home() / ".claude" / "skills"),
        help="Local skills directory (default: ~/.claude/skills)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned changes without writing anything",
    )
    p.add_argument(
        "--state-file", default=None, help="Override the per-skills-dir state file path"
    )
    p.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Per-request timeout in seconds (default 30)",
    )
    return p.parse_args(argv)


def _resolve_token(ns: argparse.Namespace) -> str:
    if ns.token:
        return ns.token.strip()
    return Path(ns.token_file).read_text().strip()


def _build_manifest_url(api_url: str, ns: argparse.Namespace) -> str:
    base = api_url.rstrip("/") + "/api/skills/manifest"
    if ns.account_uuid:
        q = urllib.parse.urlencode({"account_uuid": ns.account_uuid})
    else:
        q = urllib.parse.urlencode({"enduser_id": ns.enduser_id})
    return f"{base}?{q}"


def _http_get(url: str, token: str, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_state(state_path: Path) -> dict:
    if not state_path.exists():
        return {"owned": [], "last_run": None}
    try:
        return json.loads(state_path.read_text())
    except Exception:
        return {"owned": [], "last_run": None}


def _write_state(state_path: Path, owned: list[str]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(
            {"owned": sorted(set(owned)), "last_run": int(time.time())},
            indent=2,
        )
    )


def _process_skill(
    skill: dict,
    skills_dir: Path,
    api_url: str,
    token: str,
    timeout: float,
    dry_run: bool,
) -> tuple[bool, list[str]]:
    """Returns (made_changes, log_lines)."""
    name = skill["name"]
    target = skills_dir / name
    changes: list[str] = []

    for f in skill.get("files", []):
        rel = f["path"]
        expected = f["sha256"]
        dest = target / rel

        if dest.exists():
            local = _sha256(dest.read_bytes())
            if local == expected:
                continue
            changes.append(f"update {name}/{rel} (sha drift)")
        else:
            changes.append(f"add {name}/{rel}")

        if dry_run:
            continue

        url = api_url.rstrip("/") + f["url"]
        body = _http_get(url, token, timeout)
        # Verify the bytes match the manifest claim before writing.
        got = _sha256(body)
        if got != expected:
            raise RuntimeError(
                f"sha256 mismatch for {name}/{rel}: manifest={expected} got={got}"
            )
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)

    return (bool(changes), changes)


def _remove_orphans(
    manifest_names: set[str],
    owned: list[str],
    skills_dir: Path,
    dry_run: bool,
) -> tuple[list[str], list[str]]:
    """Returns (still_owned, removed)."""
    kept: list[str] = []
    removed: list[str] = []
    for name in owned:
        if name in manifest_names:
            kept.append(name)
            continue
        path = skills_dir / name
        if path.exists() and path.is_dir():
            if dry_run:
                removed.append(name)
            else:
                shutil.rmtree(path)
                removed.append(name)
    return kept, removed


def main(argv: list[str] | None = None) -> int:
    ns = _parse_args(argv if argv is not None else sys.argv[1:])
    try:
        token = _resolve_token(ns)
        skills_dir = Path(ns.skills_dir).expanduser()
        skills_dir.mkdir(parents=True, exist_ok=True)
        state_path = (
            Path(ns.state_file) if ns.state_file else skills_dir / STATE_FILE_NAME
        )
        state = _read_state(state_path)

        url = _build_manifest_url(ns.api_url, ns)
        manifest_bytes = _http_get(url, token, ns.timeout)
        manifest = json.loads(manifest_bytes.decode("utf-8"))

        names_in_manifest: set[str] = set()
        total_changes = 0
        for skill in manifest.get("skills", []):
            names_in_manifest.add(skill["name"])
            _, changes = _process_skill(
                skill,
                skills_dir,
                ns.api_url,
                token,
                ns.timeout,
                ns.dry_run,
            )
            for c in changes:
                print(c)
                total_changes += 1

        prev_owned = list(state.get("owned", []))
        new_owned = sorted(names_in_manifest)
        kept, removed = _remove_orphans(
            names_in_manifest,
            prev_owned,
            skills_dir,
            ns.dry_run,
        )
        for name in removed:
            print(f"remove {name}")

        if not ns.dry_run:
            _write_state(state_path, new_owned)

        print(
            f"reconcile-skills: {total_changes} file change(s), "
            f"{len(removed)} skill(s) removed, "
            f"{len(names_in_manifest)} in manifest"
        )
        return 0
    except urllib.error.HTTPError as e:
        print(f"http error: {e.code} {e.reason}", file=sys.stderr)
        return 2
    except urllib.error.URLError as e:
        print(f"network error: {e.reason}", file=sys.stderr)
        return 3
    except (OSError, RuntimeError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
