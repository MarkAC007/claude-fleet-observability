"""M6 step 15 — cc-agent run + daemon subcommands.

- `run` calls reconcile.run_once exactly once and exits with the result code.
- `daemon` loops until an unrecoverable condition; persistent 401 (3 cycles)
  exits 4; transient errors are logged and the loop continues.
"""

from __future__ import annotations

import json

import pytest


@pytest.fixture
def token_file(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    import platform

    monkeypatch.setattr(platform, "system", lambda: "Linux")
    f = tmp_path / ".config" / "cc-agent" / "token"
    f.parent.mkdir(parents=True)
    f.write_text(
        json.dumps(
            {
                "token": "t-abc",
                "machine_id": "mach-A",
                "machine_name": "alice",
                "api_url": "http://127.0.0.1:1",  # placeholder; the test overrides
                "issued_at": "2026-01-01T00:00:00+00:00",
            }
        )
    )
    return f


def test_run_calls_reconcile_once(token_file, tmp_path, monkeypatch):
    calls: list[str] = []

    def fake_run_once(ctx):
        calls.append(ctx.api_url)
        from cc_agent.reconcile import ReconcileResult

        return ReconcileResult(changes_count=0)

    monkeypatch.setattr("cc_agent.reconcile.run_once", fake_run_once)
    from cc_agent.run import run

    rc = run(api_url="http://example/", skills_dir=str(tmp_path / "skills"))
    assert rc == 0
    assert calls == ["http://example/"]


def test_daemon_exits_on_persistent_401(token_file, tmp_path, monkeypatch):
    from cc_agent.reconcile import ReconcileUnauthorised

    def always_401(ctx):
        raise ReconcileUnauthorised("revoked")

    monkeypatch.setattr("cc_agent.reconcile.run_once", always_401)
    from cc_agent.daemon import run

    rc = run(
        api_url="http://example/",
        skills_dir=str(tmp_path / "skills"),
        interval=0.01,
    )
    assert rc == 4


def test_daemon_survives_transient_500(token_file, tmp_path, monkeypatch):
    """A single bad cycle does NOT exit; only persistent 401 does."""

    calls = {"n": 0, "good": False}

    def flaky(ctx):
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("transient")
        # Third call returns clean — the daemon must have survived two errors.
        calls["good"] = True
        # Tell the daemon to stop after one good cycle.
        raise SystemExit(0)

    monkeypatch.setattr("cc_agent.reconcile.run_once", flaky)
    from cc_agent.daemon import run

    rc = run(
        api_url="http://example/",
        skills_dir=str(tmp_path / "skills"),
        interval=0.0,
    )
    assert rc == 0
    assert calls["good"]


def test_daemon_writes_log_file(token_file, tmp_path, monkeypatch):
    from cc_agent.reconcile import ReconcileResult

    n = {"i": 0}

    def fake(ctx):
        n["i"] += 1
        if n["i"] >= 2:
            raise SystemExit(0)
        return ReconcileResult(changes_count=1, log=["add x/SKILL.md"])

    monkeypatch.setattr("cc_agent.reconcile.run_once", fake)
    from cc_agent.daemon import run

    rc = run(
        api_url="http://example/",
        skills_dir=str(tmp_path / "skills"),
        interval=0.0,
    )
    assert rc == 0
    log = (tmp_path / ".config" / "cc-agent" / "cc-agent.log").read_text()
    assert "add x/SKILL.md" in log or "reconciled" in log.lower()
