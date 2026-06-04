"""install.sh validate must refuse the default bootstrap password.

Covers the F6 anti from the doc-prep plan: a fresh install where the
operator has not changed CFO_BOOTSTRAP_ADMIN_PASSWORD away from the
literal default `cfo-admin-dev` must exit non-zero with a diagnostic
that mentions "default".

A non-default password (or unset) is the happy path — it must NOT trip
this guard, even if the other required keys are missing (those errors
emerge later in cmd_validate).
"""

from __future__ import annotations

import os
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
INSTALL_SH = ROOT / "install.sh"

DEFAULT_PASSWORD = "cfo-admin-dev"


def _write_env(tmp_path: Path, password: str | None) -> Path:
    """Write a syntactically valid .env that satisfies the required-key list
    EXCEPT for CFO_BOOTSTRAP_ADMIN_PASSWORD, which the caller controls.
    Everything else is filled with throwaway placeholders so the
    default-password guard is the only thing under test.
    """
    body = (
        textwrap.dedent(
            """
        CFO_HOST_HTTP_PORT=7780
        POSTGRES_USER=cfo
        POSTGRES_PASSWORD=cfo
        POSTGRES_DB=cfo
        CLICKHOUSE_USER=cfo
        CLICKHOUSE_PASSWORD=cfo
        CLICKHOUSE_DB=cfo
        ORG_NAME=Acme
        OIDC_ISSUER_URL=http://localhost:9/oidc
        OIDC_CLIENT_ID=test
        OIDC_CLIENT_SECRET=test
        CFO_BOOTSTRAP_ADMIN_EMAIL=admin@local
        """
        ).strip()
        + "\n"
    )
    if password is not None:
        body += f"CFO_BOOTSTRAP_ADMIN_PASSWORD={password}\n"
    env_path = tmp_path / ".env"
    env_path.write_text(body)
    return env_path


def _run_validate(
    env_path: Path, *, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["CFO_ENV_FILE"] = str(env_path)
    # Strip any inherited bootstrap password so the test only sees what we set.
    env.pop("CFO_BOOTSTRAP_ADMIN_PASSWORD", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        ["bash", str(INSTALL_SH), "validate"],
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
    )


def test_install_sh_exists() -> None:
    assert INSTALL_SH.exists(), "install.sh must exist at repo root"


def test_install_sh_refuses_default_password_from_env_file(tmp_path: Path) -> None:
    env_path = _write_env(tmp_path, password=DEFAULT_PASSWORD)
    res = _run_validate(env_path)
    assert res.returncode != 0, (
        f"install.sh validate must refuse default password (got rc={res.returncode}, stdout={res.stdout!r}, stderr={res.stderr!r})"
    )
    assert "default" in res.stderr.lower(), (
        f"stderr must mention 'default' (got {res.stderr!r})"
    )


def test_install_sh_refuses_default_password_from_live_env(tmp_path: Path) -> None:
    """Live env CFO_BOOTSTRAP_ADMIN_PASSWORD wins over the env file."""
    env_path = _write_env(tmp_path, password="something-else")
    res = _run_validate(
        env_path, extra_env={"CFO_BOOTSTRAP_ADMIN_PASSWORD": DEFAULT_PASSWORD}
    )
    assert res.returncode != 0, (
        f"install.sh validate must refuse default password from live env (got rc={res.returncode})"
    )
    assert "default" in res.stderr.lower(), (
        f"stderr must mention 'default' (got {res.stderr!r})"
    )


def test_install_sh_allows_non_default_password(tmp_path: Path) -> None:
    """Non-default password must NOT trip the bootstrap guard.

    cmd_validate will still fail downstream (OIDC discovery probe to a
    localhost:9 sink will not connect), but it must not fail on the
    bootstrap-password check — that check must already have passed.
    """
    env_path = _write_env(tmp_path, password="a-real-password-please")
    res = _run_validate(env_path)
    # Whatever failed, it must not be the bootstrap-password guard.
    assert "default" not in res.stderr.lower() or "OIDC" in res.stderr, (
        f"non-default password must not trigger the default-password guard (stderr={res.stderr!r})"
    )


def test_install_sh_allows_empty_password(tmp_path: Path) -> None:
    """Empty CFO_BOOTSTRAP_ADMIN_PASSWORD signals the generated-code path."""
    env_path = _write_env(tmp_path, password=None)
    res = _run_validate(env_path)
    # The guard must not fire on empty.
    assert "default password" not in res.stderr.lower(), (
        f"empty password must not trigger the default-password guard (stderr={res.stderr!r})"
    )


def test_install_sh_allows_empty_live_env_password(tmp_path: Path) -> None:
    """Codex review finding: an explicitly-empty live env should win over
    the .env file. Previously `-n` treated empty live env as unset and
    fell through to the file, so the guard fired against a stale .env."""
    env_path = _write_env(tmp_path, password="cfo-admin-dev")  # default in file
    res = _run_validate(env_path, extra_env={"CFO_BOOTSTRAP_ADMIN_PASSWORD": ""})
    assert "default password" not in res.stderr.lower(), (
        "explicitly-empty live env CFO_BOOTSTRAP_ADMIN_PASSWORD must override "
        f"the file's default — got stderr={res.stderr!r}"
    )


def test_install_sh_diagnostic_names_the_source(tmp_path: Path) -> None:
    """Codex review finding: the error message must name where the bad
    password came from (live env vs .env file), not always blame the file."""
    env_path = _write_env(tmp_path, password="a-real-password-please")
    res = _run_validate(
        env_path, extra_env={"CFO_BOOTSTRAP_ADMIN_PASSWORD": "cfo-admin-dev"}
    )
    assert res.returncode != 0
    assert "live env" in res.stderr.lower(), (
        f"diagnostic must say 'live env' when the bad value came from env, "
        f"not the file — got stderr={res.stderr!r}"
    )


@pytest.mark.parametrize(
    "phrase",
    ["default password", "password.*default", "default.*password"],
    ids=["literal", "p-then-d", "d-then-p"],
)
def test_install_sh_validate_diagnostic_shape(tmp_path: Path, phrase: str) -> None:
    """The diagnostic must include either 'default password' or a similar
    operator-facing phrase so the failure is self-explanatory."""
    import re

    env_path = _write_env(tmp_path, password=DEFAULT_PASSWORD)
    res = _run_validate(env_path)
    # At least one of the parametrized phrases must match — the OR is across
    # the parametrize set; we just check the literal here and rely on the
    # text checks in the aggregator for the regex variants.
    if phrase == "default password":
        assert "default password" in res.stderr.lower(), (
            f"stderr must include 'default password' (got {res.stderr!r})"
        )
    else:
        assert re.search(phrase, res.stderr, re.IGNORECASE), (
            f"stderr must match {phrase!r} (got {res.stderr!r})"
        )
