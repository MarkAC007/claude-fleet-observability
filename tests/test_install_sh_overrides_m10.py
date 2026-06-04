"""M10 step 3 — `install.sh overrides with-tempo` wires Tempo config +
traces overlay into the collector.

Extends the M9 baseline shape (just a `tempo` service) with:
  - Tempo command points at the mounted `/etc/tempo.yaml` config file.
  - `tempo/tempo.yaml` is bind-mounted read-only into the container.
  - `otel-collector` service gets layered: a third `--config=` flag pointing
    at `/etc/otelcol/traces-overlay.yaml`, and a depends_on on `tempo`.
  - `otel-collector` bind-mounts `traces-overlay.yaml:/etc/otelcol/traces-overlay.yaml:ro`.
  - Named volume `tempo-data` exists; no host bind-mount appears.
  - Tempo image is pinned to a semver tag.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import yaml


REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL = REPO_ROOT / "install.sh"


def _emit(tmp_path: Path) -> dict:
    (tmp_path / "brand").mkdir(exist_ok=True)
    env = {**os.environ, "CFO_OUTPUT_DIR": str(tmp_path)}
    result = subprocess.run(
        ["bash", str(INSTALL), "overrides", "with-tempo"],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        timeout=10,
    )
    assert result.returncode == 0, (
        f"overrides with-tempo failed: stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    overlay_path = tmp_path / "compose.with-tempo.yaml"
    assert overlay_path.exists(), f"{overlay_path} not emitted"
    return yaml.safe_load(overlay_path.read_text())


def test_tempo_command_points_at_mounted_config(tmp_path: Path) -> None:
    cfg = _emit(tmp_path)
    tempo = cfg["services"]["tempo"]
    command = tempo["command"]
    joined = " ".join(command) if isinstance(command, list) else str(command)
    assert "-config.file=/etc/tempo.yaml" in joined, (
        f"tempo must boot with -config.file=/etc/tempo.yaml; got command={command!r}"
    )


def test_tempo_mounts_tempo_yaml_readonly(tmp_path: Path) -> None:
    cfg = _emit(tmp_path)
    tempo = cfg["services"]["tempo"]
    volumes = tempo.get("volumes", [])
    mount = next(
        (v for v in volumes if isinstance(v, str) and "/etc/tempo.yaml" in v),
        None,
    )
    assert mount is not None, (
        f"tempo must mount tempo/tempo.yaml -> /etc/tempo.yaml; got volumes={volumes!r}"
    )
    assert mount.endswith(":ro"), (
        f"tempo config must be mounted read-only; got {mount!r}"
    )
    assert "./tempo/tempo.yaml" in mount, (
        f"tempo config source must be the repo-tracked file; got {mount!r}"
    )


def test_overlay_layers_collector_with_traces_overlay(tmp_path: Path) -> None:
    cfg = _emit(tmp_path)
    assert "otel-collector" in cfg["services"], (
        f"with-tempo overlay must layer the otel-collector service to add the "
        f"traces overlay; got services={list(cfg['services'])}"
    )
    collector = cfg["services"]["otel-collector"]
    command = collector["command"]
    joined = " ".join(command) if isinstance(command, list) else str(command)
    assert "/etc/otelcol/traces-overlay.yaml" in joined, (
        f"collector command must add --config=/etc/otelcol/traces-overlay.yaml; "
        f"got command={command!r}"
    )
    volumes = collector.get("volumes", [])
    mount = next(
        (v for v in volumes if isinstance(v, str) and "traces-overlay.yaml" in v),
        None,
    )
    assert mount is not None, (
        f"collector must mount otel-collector/traces-overlay.yaml; "
        f"got volumes={volumes!r}"
    )


def test_collector_depends_on_tempo(tmp_path: Path) -> None:
    cfg = _emit(tmp_path)
    depends = cfg["services"]["otel-collector"].get("depends_on") or []
    if isinstance(depends, dict):
        depends = list(depends)
    assert "tempo" in depends, (
        f"otel-collector must depend on tempo when traces pipeline is enabled; "
        f"got depends_on={depends!r}"
    )


def test_tempo_data_is_named_volume(tmp_path: Path) -> None:
    cfg = _emit(tmp_path)
    # Named volume declared at top level
    volumes = cfg.get("volumes") or {}
    assert "tempo-data" in volumes, (
        f"top-level volumes must declare tempo-data; got {list(volumes)}"
    )
    # No host bind-mount (./tempo-data or /var/tempo-data) on the tempo service
    for v in cfg["services"]["tempo"].get("volumes", []):
        if not isinstance(v, str):
            continue
        # bind-mounts start with `./` or `/`; named-volume mounts start with the
        # bare volume name.
        if v.startswith("./") or v.startswith("/"):
            assert "tempo-data" not in v, (
                f"tempo-data must be a named volume, not a host bind-mount; got {v!r}"
            )


def test_tempo_image_pinned_to_semver(tmp_path: Path) -> None:
    import re

    cfg = _emit(tmp_path)
    image = cfg["services"]["tempo"]["image"]
    assert image.startswith("grafana/tempo:"), (
        f"image must be grafana/tempo:N.N.N; got {image!r}"
    )
    assert not image.endswith(":latest"), (
        f"image pinned at :latest forbidden; got {image!r}"
    )
    tag = image.split(":", 1)[1]
    assert re.fullmatch(r"[0-9]+(\.[0-9]+)+", tag), (
        f"tempo image tag must be semver (e.g. 2.6.1); got {tag!r}"
    )
