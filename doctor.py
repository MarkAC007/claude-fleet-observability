#!/usr/bin/env python3
"""doctor.py — health-check the claude-fleet-observability install.

Single-file, stdlib-only. Designed to ship through the same channels as
install.sh: copied onto the host, run by the operator after install or on
suspicion of drift.

Exit code: 0 iff every check reports OK (or WARN). Any FAIL → non-zero.

Usage:
    ./doctor.py                # run every check
    ./doctor.py --skip-docker  # skip the docker daemon + compose checks
    ./doctor.py --skip-env     # skip the .env required-key + brand-asset checks
    ./doctor.py --skip-oidc    # skip the OIDC discovery probe
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import ssl
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent
REQUIRED_ENV_KEYS = (
    "CFO_HOST_HTTP_PORT",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_DB",
    "CLICKHOUSE_USER",
    "CLICKHOUSE_PASSWORD",
    "CLICKHOUSE_DB",
    "ORG_NAME",
)
BASE_COMPOSE_SERVICES = (
    "otel-collector",
    "prometheus",
    "clickhouse",
    "postgres",
    "caddy",
    "web",
    "mock-oidc",
)


class _Report:
    """Aggregates check outputs and the final exit code."""

    def __init__(self) -> None:
        self._failed = False

    def line(self, status: str, msg: str) -> None:
        if status == "FAIL":
            self._failed = True
        print(f"  [{status:4s}] {msg}")

    @property
    def failed(self) -> bool:
        return self._failed


def _check_docker(rep: _Report) -> None:
    print("Docker:")
    if not shutil.which("docker"):
        rep.line("FAIL", "`docker` not on PATH")
        return
    res = subprocess.run(
        ["docker", "version", "--format", "{{.Server.Version}}"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if res.returncode != 0:
        rep.line("FAIL", f"docker daemon unreachable: {res.stderr.strip()}")
        return
    rep.line("OK", f"docker daemon {res.stdout.strip()}")

    # `docker compose ps` over the base service set, by name.
    cp = subprocess.run(
        ["docker", "compose", "ps", "--format", "json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if cp.returncode != 0:
        rep.line(
            "WARN",
            "`docker compose ps` failed (stack not running?); "
            f"stderr={cp.stderr.strip()}",
        )
        return
    running_names = set()
    for raw_line in cp.stdout.splitlines():
        raw_line = raw_line.strip()
        if not raw_line.startswith("{"):
            continue
        # Don't pull in json just to read one field — naive substring is fine.
        for svc in BASE_COMPOSE_SERVICES:
            if f'"Service":"{svc}"' in raw_line and '"State":"running"' in raw_line:
                running_names.add(svc)
    for svc in BASE_COMPOSE_SERVICES:
        if svc in running_names:
            rep.line("OK", f"compose service {svc} running")
        else:
            rep.line("WARN", f"compose service {svc} not running")


def _check_healthz(rep: _Report, port: int) -> None:
    print("\nHealthz:")
    url = f"http://localhost:{port}/healthz"
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            if resp.status == 200:
                rep.line("OK", f"{url} → 200")
                return
            rep.line("FAIL", f"{url} → {resp.status}")
    except (urllib.error.URLError, socket.timeout, ConnectionError) as exc:
        rep.line("FAIL", f"{url} unreachable: {exc}")


def _check_env(rep: _Report) -> None:
    print("\nEnv:")
    env_path = REPO_ROOT / ".env"
    if not env_path.exists():
        rep.line(
            "FAIL",
            ".env missing — copy .env.example and edit before running install.sh",
        )
        return
    rep.line("OK", ".env present")
    content = env_path.read_text()
    seen_keys = {
        line.split("=", 1)[0].strip()
        for line in content.splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    }
    for key in REQUIRED_ENV_KEYS:
        if key in seen_keys:
            rep.line("OK", f".env has {key}")
        else:
            rep.line("FAIL", f".env missing required key {key}")

    # Brand assets: paths declared via ORG_LOGO_URL / ORG_FAVICON_URL that
    # start with `/brand/` must exist under ./brand/.
    brand_dir = REPO_ROOT / "brand"
    for key in ("ORG_LOGO_URL", "ORG_FAVICON_URL"):
        value = _extract_env_value(content, key)
        if value and value.startswith("/brand/"):
            asset_path = brand_dir / value.removeprefix("/brand/")
            if asset_path.exists():
                rep.line("OK", f"brand asset {asset_path.name} present")
            else:
                rep.line(
                    "FAIL",
                    f"brand asset {key}={value} declared but {asset_path} missing",
                )


def _extract_env_value(content: str, key: str) -> str | None:
    for line in content.splitlines():
        if line.lstrip().startswith("#"):
            continue
        if "=" not in line:
            continue
        k, _, v = line.partition("=")
        if k.strip() == key:
            return v.strip().strip('"').strip("'")
    return None


def _check_oidc(rep: _Report) -> None:
    print("\nOIDC:")
    env_path = REPO_ROOT / ".env"
    if not env_path.exists():
        rep.line("WARN", ".env missing — skipping OIDC probe")
        return
    issuer = _extract_env_value(env_path.read_text(), "OIDC_ISSUER_URL")
    if not issuer:
        rep.line("WARN", "OIDC_ISSUER_URL unset in .env — skipping OIDC probe")
        return
    discovery = issuer.rstrip("/") + "/.well-known/openid-configuration"
    try:
        ctx = ssl.create_default_context()
        with urllib.request.urlopen(discovery, timeout=5, context=ctx) as resp:
            if resp.status == 200:
                rep.line("OK", f"OIDC discovery reachable at {discovery}")
                return
            rep.line("FAIL", f"OIDC discovery returned {resp.status}: {discovery}")
    except (urllib.error.URLError, socket.timeout, ConnectionError) as exc:
        rep.line("FAIL", f"OIDC discovery unreachable: {discovery} ({exc})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="doctor",
        description=(
            "Health-check the claude-fleet-observability install. "
            "Exits 0 iff every check reports OK or WARN."
        ),
    )
    parser.add_argument(
        "--skip-docker",
        action="store_true",
        help="skip the docker daemon + compose-status checks",
    )
    parser.add_argument(
        "--skip-env",
        action="store_true",
        help="skip the .env required-key + brand-asset checks",
    )
    parser.add_argument(
        "--skip-oidc",
        action="store_true",
        help="skip the OIDC discovery probe",
    )
    args = parser.parse_args(argv)

    port_str = os.environ.get("CFO_HOST_HTTP_PORT", "7780")
    try:
        port = int(port_str)
    except ValueError:
        port = 7780

    print(f"claude-fleet-observability doctor — repo: {REPO_ROOT}")
    print()

    rep = _Report()
    if not args.skip_docker:
        _check_docker(rep)
    if not args.skip_env:
        _check_env(rep)
    _check_healthz(rep, port)
    if not args.skip_oidc:
        _check_oidc(rep)

    print()
    if rep.failed:
        print("FAIL: one or more checks failed.")
        return 1
    print("OK: all checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
