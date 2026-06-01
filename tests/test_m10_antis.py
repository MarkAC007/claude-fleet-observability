"""M10 step 9 — single structural Anti aggregator.

Pins every architectural Anti from plan.md as a static structural assertion.
Runs cheaply at the unit-test layer; fires loudly if a future milestone or
regression silently re-enables Tempo in the base profile, breaks the
trace<->event join key, grows a new top-level dependency, or widens the
public surface of the dashboard.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parent.parent


# (1) Tempo container is NOT in the base compose.yaml.
def test_anti_base_compose_has_no_tempo_service() -> None:
    compose = yaml.safe_load((REPO_ROOT / "compose.yaml").read_text())
    services = compose.get("services") or {}
    assert "tempo" not in services, (
        f"compose.yaml must NOT include a `tempo` service — Tempo is opt-in via "
        f"compose.with-tempo.yaml overlay only (DESIGN §3). Got services={list(services)}."
    )


# (2) Traces pipeline is NOT in base otel-collector/config.yaml.
def test_anti_base_collector_has_no_traces_pipeline() -> None:
    cfg = yaml.safe_load((REPO_ROOT / "otel-collector" / "config.yaml").read_text())
    pipelines = ((cfg.get("service") or {}).get("pipelines") or {})
    assert "traces" not in pipelines, (
        f"base otel-collector/config.yaml must NOT declare a traces pipeline — "
        f"traces are layered via traces-overlay.yaml only. Got pipelines={list(pipelines)}."
    )


# (3) CFO_TRACES_ENABLED defaults to false in .env.example.
def test_anti_traces_flag_defaults_to_false() -> None:
    lines = (REPO_ROOT / ".env.example").read_text().splitlines()
    assert "CFO_TRACES_ENABLED=false" in lines, (
        "CFO_TRACES_ENABLED must default to false in .env.example (DESIGN §15 #7)."
    )
    # And it must NOT appear anywhere as =true (that would be a tip-toed enable).
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        assert stripped != "CFO_TRACES_ENABLED=true", (
            "CFO_TRACES_ENABLED must never default to true in .env.example; "
            "found uncommented true on a line"
        )


# (4) /api/traces routes + dashboard view return 404 when flag missing —
#     not 401/403. Static asserts on the source: each handler reads the env
#     and raises 404 / returns JSONResponse(404) when missing.
def test_anti_traces_api_404_when_unset() -> None:
    src = (REPO_ROOT / "web" / "cfo_web" / "traces_api.py").read_text()
    assert "_traces_enabled" in src, "traces_api must guard via _traces_enabled()"
    assert "404" in src, "traces_api guard must raise 404 (not 401/403)"
    # The guard reads env at request time (avoids the M6 module-import-time
    # env-capture footgun documented in [memory:harness]).
    assert "os.environ.get" in src, (
        "traces_api guard must read CFO_TRACES_ENABLED at request time, "
        "not capture at module import (per harness followup)"
    )


def test_anti_dashboard_whats_slow_404_when_unset() -> None:
    src = (REPO_ROOT / "web" / "cfo_web" / "app.py").read_text()
    # The /dashboard/whats-slow route exists AND guards via _traces_enabled.
    assert '/dashboard/whats-slow' in src
    # Adjacent CFO_TRACES_ENABLED guard
    assert "CFO_TRACES_ENABLED" in src, (
        "dashboard_whats_slow handler must guard on CFO_TRACES_ENABLED"
    )


# (5) Tempo image pinned to semver in install.sh.
def test_anti_tempo_image_pinned_semver() -> None:
    install = (REPO_ROOT / "install.sh").read_text()
    m = re.search(r'TEMPO_IMAGE="grafana/tempo:([0-9]+(?:\.[0-9]+)+)"', install)
    assert m, (
        "install.sh TEMPO_IMAGE must be `grafana/tempo:<semver>` (e.g. 2.6.1); "
        "none found"
    )


# (6) compose.with-tempo.yaml (generated) mounts a non-empty tempo/tempo.yaml.
def test_anti_tempo_yaml_is_non_empty_and_mounted() -> None:
    tempo_yaml = REPO_ROOT / "tempo" / "tempo.yaml"
    assert tempo_yaml.exists()
    assert tempo_yaml.stat().st_size > 0, "tempo/tempo.yaml must not be empty"
    # The mount string appears literally in install.sh's heredoc.
    install = (REPO_ROOT / "install.sh").read_text()
    assert "./tempo/tempo.yaml:/etc/tempo.yaml:ro" in install, (
        "install.sh _emit_tempo_overlay must bind-mount ./tempo/tempo.yaml read-only"
    )


# (7) session.id is NOT in traces-overlay's delete actions.
def test_anti_traces_overlay_preserves_session_id() -> None:
    cfg = yaml.safe_load((REPO_ROOT / "otel-collector" / "traces-overlay.yaml").read_text())
    for name, body in (cfg.get("processors") or {}).items():
        if not name.startswith("attributes"):
            continue
        for action in (body.get("actions") or []):
            if action.get("action") == "delete":
                assert action.get("key") != "session.id", (
                    f"traces-overlay processor {name!r} must NOT delete session.id — "
                    f"that breaks trace<->event join-back (DESIGN §16 mitigation is "
                    f"metrics-only)."
                )


# (8) web/requirements.txt is byte-equal to the M4 baseline.
def test_anti_web_requirements_byte_equal_to_baseline() -> None:
    # Baseline computed at M10 plan time: file unchanged since commit c5c17a5
    # (M4 pyyaml addition). Any new dep would invalidate the M10 "Tempo client
    # uses existing httpx — no new top-level dep" constraint.
    EXPECTED_SHA256 = "7bb984c33091e3443a72dc799c2959dbf0563b0bf0e2383a5c5e954a8ed2258a"
    actual = hashlib.sha256(
        (REPO_ROOT / "web" / "requirements.txt").read_bytes()
    ).hexdigest()
    assert actual == EXPECTED_SHA256, (
        f"web/requirements.txt must stay byte-equal to its M4 baseline "
        f"(expected {EXPECTED_SHA256}, got {actual}). M10 ships no new "
        f"top-level dep — Tempo client uses existing httpx."
    )


# (9) Caddyfile gains no anonymous bypass for /api/traces or /dashboard.
def test_anti_caddyfile_no_anonymous_traces_or_dashboard_bypass() -> None:
    caddyfile = (REPO_ROOT / "Caddyfile").read_text()
    # `handle /api/traces` or `handle /dashboard` would route around the
    # forward_auth catchall. Both must NOT exist.
    forbidden = ("handle /api/traces", "handle /dashboard")
    for pattern in forbidden:
        assert pattern not in caddyfile, (
            f"Caddyfile must not include `{pattern}` — traces + dashboard ride "
            f"the existing OIDC forward_auth catchall (no anonymous bypass)."
        )


# (10) install.sh validate does NOT require CFO_TRACES_ENABLED.
def test_anti_install_sh_validate_does_not_require_traces_flag() -> None:
    install = (REPO_ROOT / "install.sh").read_text()
    # REQUIRED_KEYS=(...) block; CFO_TRACES_ENABLED must NOT appear inside.
    m = re.search(r"REQUIRED_KEYS=\(([^)]*)\)", install, re.DOTALL)
    assert m, "REQUIRED_KEYS array missing from install.sh"
    body = m.group(1)
    assert "CFO_TRACES_ENABLED" not in body, (
        f"CFO_TRACES_ENABLED must be optional — install.sh validate must NOT "
        f"add it to REQUIRED_KEYS. Got REQUIRED_KEYS body: {body!r}"
    )


# (11) install.sh overrides minimal emits zero compose.with-tempo.yaml.
#      (Already covered structurally by tests/test_install_sh_overrides.py
#      ::test_overrides_minimal_emits_no_file — re-pinning the source path
#      here to make the M10 plan-step coverage obvious.)
def test_anti_minimal_profile_path_unchanged_in_install_sh() -> None:
    install = (REPO_ROOT / "install.sh").read_text()
    # The `minimal)` case in cmd_overrides must rm the tempo overlay.
    m = re.search(r'minimal\)(.*?);;', install, re.DOTALL)
    assert m, "install.sh `minimal)` arm missing"
    assert 'rm -f' in m.group(1) and 'compose.with-tempo.yaml' in m.group(1), (
        "minimal profile must explicitly rm any stale compose.with-tempo.yaml"
    )


# (12) Synthetic span fixture passes its own structural test — covered by
# tests/test_synthetic_spans_fixture.py. (No-op here; the M10 Anti is the
# discovery of the fixture file.)
def test_anti_synthetic_spans_fixture_exists() -> None:
    assert (REPO_ROOT / "tests" / "fixtures" / "synthetic_spans.json").exists()


# (13) Tempo block_retention == 720h (30d verbatim).
def test_anti_tempo_retention_is_30_days_verbatim() -> None:
    cfg = yaml.safe_load((REPO_ROOT / "tempo" / "tempo.yaml").read_text())
    assert cfg["compactor"]["compaction"]["block_retention"] == "720h"


# (14) Tempo data path is a named docker volume `tempo-data`; no host mount.
def test_anti_tempo_data_is_named_volume_not_host_bind() -> None:
    install = (REPO_ROOT / "install.sh").read_text()
    # The generated overlay should declare `volumes:\n  tempo-data:` (named
    # volume) and bind it as `tempo-data:/var/tempo` — never a host path.
    assert "tempo-data:/var/tempo" in install, (
        "tempo container must mount the named tempo-data volume at /var/tempo"
    )
    # No `./tempo-data:` or `/var/cfo-tempo-data:` (host paths) should appear.
    assert "./tempo-data" not in install, (
        "tempo-data must be a named volume, not a host bind-mount"
    )


# Note: README documentation assertion lives in tests/test_m10_readme.py
# (its own step in plan.md so the README write is in a dedicated TDD cycle).
