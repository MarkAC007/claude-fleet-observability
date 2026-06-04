"""M4 step 14 — compose.yaml & overlay-file invariants.

The collector now reads two `--config` files: the M1 base config plus the
M4 overlay. The web container bind-mounts the same overlay file RW so
`POST /api/admin/redaction/apply` can write to a path the collector reads.

Anti-suite:
- Web service does NOT bind `/var/run/docker.sock` (no docker-engine
  privileges in this milestone).
- Collector is still NOT exposed on the host directly.
- `otel-collector/redaction-overlay.yaml` exists in the repo as a stub so
  the first `docker compose up` after M4 boots cleanly.
"""

from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
COMPOSE = REPO / "compose.yaml"
OVERLAY_FILE = REPO / "otel-collector" / "redaction-overlay.yaml"


def _compose() -> dict:
    return yaml.safe_load(COMPOSE.read_text())


def test_redaction_overlay_stub_file_exists():
    assert (
        OVERLAY_FILE.exists()
    ), f"{OVERLAY_FILE} must ship as an empty stub so compose up works on first boot"
    # File must parse as YAML.
    doc = yaml.safe_load(OVERLAY_FILE.read_text()) or {}
    assert isinstance(doc, dict)


def test_collector_command_loads_overlay_as_second_config():
    cfg = _compose()
    cmd = cfg["services"]["otel-collector"]["command"]
    # Allow both list and string forms.
    if isinstance(cmd, str):
        cmd_text = cmd
    else:
        cmd_text = " ".join(cmd)
    assert "--config=/etc/otelcol/config.yaml" in cmd_text
    assert "--config=/etc/otelcol/redaction-overlay.yaml" in cmd_text


def test_collector_mounts_overlay_file_rw():
    cfg = _compose()
    vols = cfg["services"]["otel-collector"]["volumes"]
    mount = next(
        (v for v in vols if "redaction-overlay.yaml" in v),
        None,
    )
    assert mount is not None, "collector must bind-mount redaction-overlay.yaml"
    # Read-write — RO would defeat the apply endpoint's write.
    assert not mount.endswith(":ro"), f"overlay mount must be RW; got {mount!r}"


def test_web_service_mounts_overlay_file_rw():
    cfg = _compose()
    web = cfg["services"]["web"]
    vols = web.get("volumes") or []
    mount = next(
        (v for v in vols if "redaction-overlay.yaml" in v),
        None,
    )
    assert (
        mount is not None
    ), "web must bind-mount redaction-overlay.yaml for apply to write"
    assert not mount.endswith(":ro"), f"web overlay mount must be RW; got {mount!r}"


def test_web_service_has_overlay_path_env():
    cfg = _compose()
    env = cfg["services"]["web"].get("environment") or {}
    if isinstance(env, list):
        env = dict(e.split("=", 1) for e in env)
    val = env.get("CFO_REDACTION_OVERLAY_PATH", "")
    assert (
        "redaction-overlay.yaml" in val
    ), f"web must set CFO_REDACTION_OVERLAY_PATH; got {val!r}"


def test_web_service_does_not_bind_docker_socket():
    """Anti — DESIGN-level constraint: no docker-engine privileges in M4."""
    cfg = _compose()
    web = cfg["services"]["web"]
    vols = web.get("volumes") or []
    for v in vols:
        assert (
            "docker.sock" not in v
        ), f"web service must not bind the docker socket; offending mount: {v!r}"


def test_collector_still_internal_only():
    """Anti — collector is reached via the docker-compose network, not the host."""
    cfg = _compose()
    coll = cfg["services"]["otel-collector"]
    assert (
        "ports" not in coll
    ), "otel-collector must not publish host ports; clients go via Caddy"


def test_base_collector_config_unchanged_processors():
    """The overlay redefines pipeline processor lists; the M1 base names are still here."""
    base = REPO / "otel-collector" / "config.yaml"
    base_doc = yaml.safe_load(base.read_text())
    pipelines = base_doc["service"]["pipelines"]
    assert "batch" in pipelines["logs"]["processors"]
    assert (
        "attributes/drop_high_cardinality_for_metrics"
        in pipelines["metrics"]["processors"]
    )
