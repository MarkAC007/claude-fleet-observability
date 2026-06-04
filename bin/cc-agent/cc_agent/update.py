"""cc-agent update — cosign-verified auto-update.

Flow:
1. GET /api/agent/release with the per-user bearer.
2. Resolve current platform → download `.pyz` + `.sig.bundle`.
3. `cosign verify-blob --bundle <sig> --certificate-identity-regexp <pattern>
   --certificate-oidc-issuer <issuer> <pyz>`.
4. On verify success: copy current → `.bak.pyz`, atomic-rename new → current.
5. Exec the new binary with `--check-self`. On non-zero, restore backup.

Exit codes:
- 0  — success.
- 5  — cosign binary missing on PATH (refuse to update without verification).
- 6  — cosign verification failed (signature mismatch / expired cert).
- 7  — new binary failed --check-self; old binary restored.
- 3  — network / IO error.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

import httpx

from cc_agent.config import token_path


def _platform_key() -> str:
    system = platform.system()
    machine = platform.machine().lower()
    if system == "Linux":
        return "linux_x86_64"
    if system == "Darwin":
        return "macos_arm64" if machine in ("arm64", "aarch64") else "macos_x86_64"
    if system == "Windows":
        return "windows_x86_64"
    return "linux_x86_64"


def _cosign_present() -> bool:
    return shutil.which("cosign") is not None


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def _current_binary_path() -> Path:
    # In a shiv-bundled deploy, `sys.argv[0]` resolves to the .pyz.
    return Path(sys.argv[0]).resolve()


def _read_bearer() -> tuple[str, str, str]:
    tp = token_path()
    if not tp.exists():
        raise FileNotFoundError(f"no token at {tp}")
    data = json.loads(tp.read_text())
    return data["token"], data["machine_id"], data["api_url"]


def run(*, api_url: Optional[str], dry_run: bool = False) -> int:
    try:
        token, machine_id, default_api = _read_bearer()
    except FileNotFoundError as exc:
        print(f"cc-agent update: {exc}")
        return 3

    base = (api_url or default_api).rstrip("/")
    try:
        with httpx.Client() as client:
            r = client.get(
                f"{base}/api/agent/release",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-CC-Agent-Machine-Id": machine_id,
                },
                timeout=15.0,
            )
            r.raise_for_status()
            release = r.json()
    except httpx.HTTPError as exc:
        print(f"cc-agent update: release lookup failed: {exc}")
        return 3

    key = _platform_key()
    plat = release.get("platforms", {}).get(key) or {}
    url = plat.get("url")
    sig_url = plat.get("signature_url")
    if not url or not sig_url:
        print(f"cc-agent update: no release URLs for platform {key}")
        return 3

    # Hard refuse without cosign.
    if not _cosign_present():
        print(
            "cc-agent update: cosign not on PATH — refusing to update without verification"
        )
        return 5

    current = _current_binary_path()
    new_path = current.with_name(current.stem + ".new.pyz")
    bundle_path = current.with_name(current.stem + ".sig.bundle")

    try:
        with httpx.Client() as client:
            pyz_resp = client.get(url, timeout=60.0)
            pyz_resp.raise_for_status()
            sig_resp = client.get(sig_url, timeout=15.0)
            sig_resp.raise_for_status()
    except httpx.HTTPError as exc:
        print(f"cc-agent update: download failed: {exc}")
        return 3

    if dry_run:
        print(
            f"cc-agent update: dry run — would install {release.get('current_version')}"
        )
        return 0

    new_path.write_bytes(pyz_resp.content)
    bundle_path.write_bytes(sig_resp.content)

    # Cosign verify-blob keyless.
    identity_re = release.get("cosign_identity_regex") or ""
    issuer = release.get("cosign_oidc_issuer") or ""
    verify_cmd = [
        "cosign",
        "verify-blob",
        "--bundle",
        str(bundle_path),
        "--certificate-identity-regexp",
        identity_re,
        "--certificate-oidc-issuer",
        issuer,
        str(new_path),
    ]
    cp = _run(verify_cmd)
    if cp.returncode != 0:
        print(f"cc-agent update: cosign verify failed: {cp.stderr}")
        new_path.unlink(missing_ok=True)
        bundle_path.unlink(missing_ok=True)
        return 6

    # Snapshot current → .bak.pyz, atomic-rename new → current.
    bak = current.with_name(current.stem + ".bak.pyz")
    shutil.copy2(current, bak)
    new_path.replace(current)

    # Self-check: exec the new binary with --check-self.
    self_check = _run([sys.executable, str(current), "--check-self"])
    if self_check.returncode != 0:
        print(
            f"cc-agent update: --check-self failed: {self_check.stderr} — restoring backup"
        )
        bak.replace(current)
        return 7

    print(f"cc-agent update: installed {release.get('current_version')}")
    return 0
